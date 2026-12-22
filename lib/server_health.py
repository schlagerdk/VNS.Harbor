#!/usr/bin/env python3
"""How the server itself is: its disks, memory, swap and load over time, its OS updates, and a mail when one of them
needs someone (Settings, Health and Notifications).

cron runs it every 5 minutes (/etc/cron.d/vns-health, installed with keep-alive): each run adds a sample (kept 7 days),
with each site's memory and CPU (its service's cgroup, sites.json),
reads the OS updates once an hour, and, while the alerts are on, mails what crossed its limit and what is fine again:

  disk      a disk used past its percent
  memory    memory used past its percent, two samples in a row (not a moment's peak)
  swap      swap used past its percent
  updates   security updates waiting (or any updates, as chosen)
  reboot    the server asks to be rebooted after an update

  server_health.py --run             a sample, the updates when due, and the alerts (cron runs this)
  server_health.py --json            how the server is now, with the samples, as JSON (the admin's Health)
  server_health.py --updates         read the OS updates now
  server_health.py --install         the cron job
  server_health.py --unattended      turn on automatic security updates (unattended-upgrades)
  server_health.py --test EMAIL...   a test mail of how the server is now
"""
import argparse
from datetime import datetime
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

STATE = Path("/var/lib/harbor/health")
SETTINGS = Path("/etc/harbor/health-alerts.json")
CRON = Path("/etc/cron.d/vns-health")
AUTO_UPGRADES = Path("/etc/apt/apt.conf.d/20auto-upgrades")
REBOOT = Path("/var/run/reboot-required")
# Security updates the server installs by itself (unattended-upgrades, once a day) are told only when they have waited
# this long: else each would be mailed when it comes, and as fine again hours later
UNATTENDED_GRACE = 2 * 24 * 3600
APT_CHECK = Path("/usr/lib/update-notifier/apt-check")
KEEP = 7 * 86400
UPDATES_EVERY = 3600
FILESYSTEMS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "jfs", "reiserfs"}
# Each site's service is a cgroup of systemd's: what it uses is read there (a site a folder in /var/www, its service of
# its name)
CGROUP = Path("/sys/fs/cgroup/system.slice")
UNITS = Path("/etc/systemd/system")
WEB_ROOT = Path("/var/www")
# A site's CPU between two samples further apart than this is not told (the job did not run in between)
SITE_GAP = 15 * 60
# The sites' folders on disk are measured once an hour: du reads every file, too much for every 5 minutes
DISK_EVERY = 3600
DEFAULTS = {"enabled": False, "emails": [], "disk": 85, "memory": 90, "swap": 50, "updates": "security", "reboot": True}
CHECKS = {
	"disk": "Disk almost full",
	"memory": "Memory almost full",
	"swap": "Swap in use",
	"updates": "Updates waiting",
	"reboot": "Reboot needed",
}
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

report = None


def mailer():
	"""site_report (the mail server, and the mail's HTML), loaded only when a mail is sent"""
	global report
	if report is None:
		spec = importlib.util.spec_from_file_location("vns_health_site_report", Path(__file__).with_name("site_report.py"))
		report = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(report)
	return report


def read_json(path, default):
	try:
		return json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return default


def write_json(path, data):
	path = Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}.{os.getpid()}")
	temporary.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
	os.replace(temporary, path)


# ---- the settings
def load_settings(path=SETTINGS):
	saved = read_json(path, {})
	return {**DEFAULTS, **{key: value for key, value in saved.items() if key in DEFAULTS}} if isinstance(saved, dict) else dict(DEFAULTS)


def validate_settings(data):
	if not isinstance(data, dict) or set(data) - set(DEFAULTS):
		raise ValueError("Expected the health alerts' settings")
	data = {**DEFAULTS, **data}
	if not isinstance(data["enabled"], bool):
		raise ValueError("The alerts are on or off")
	emails = data["emails"]
	if not isinstance(emails, list) or len(emails) > 20 or not all(isinstance(item, str) and EMAIL.fullmatch(item) for item in emails):
		raise ValueError("Each recipient must be an e-mail address")
	if data["enabled"] and not emails and not mailer().default_recipients():
		raise ValueError("Give at least one e-mail address for the alerts, or default recipients on the mail server")
	for key in ("disk", "memory", "swap"):
		value = data[key]
		# 0: not watched
		if isinstance(value, bool) or not isinstance(value, int) or not (value == 0 or 10 <= value <= 99):
			raise ValueError(f"The {key} limit is a percent from 10 to 99, or 0 for none")
	if data["updates"] not in ("security", "any", "off"):
		raise ValueError("Updates are security, any or off")
	if not isinstance(data["reboot"], bool):
		raise ValueError("Reboot needed is on or off")
	return data


# ---- a sample
def memory(meminfo=Path("/proc/meminfo")):
	"""{memory, swap}: the percent used of each (swap None without any)"""
	values = {}
	for line in meminfo.read_text().splitlines():
		name, _, rest = line.partition(":")
		values[name] = int(rest.split()[0]) if rest.split() else 0
	total, available = values.get("MemTotal", 0), values.get("MemAvailable", values.get("MemFree", 0))
	swap_total, swap_free = values.get("SwapTotal", 0), values.get("SwapFree", 0)
	# The page cache and the like: in use, but given back whenever a program needs the room, so not counted as used.
	# Proxmox counts it (all but the free memory): what it says is the two together
	cache = max(0, available - values.get("MemFree", available))
	return {"memory": round(100 * (total - available) / total, 1) if total else 0,
			"memory_mb": round(total / 1024), "cache_mb": round(cache / 1024),
			"swap": round(100 * (swap_total - swap_free) / swap_total, 1) if swap_total else None, "swap_mb": round(swap_total / 1024)}


def disks(mounts=Path("/proc/mounts"), statvfs=os.statvfs):
	"""Each disk the server keeps files on, once (by its device): {mount: {used: percent, size_gb, free_gb}}"""
	found, seen = {}, set()
	for line in mounts.read_text().splitlines():
		parts = line.split()
		if len(parts) < 3 or parts[2] not in FILESYSTEMS or parts[0] in seen or parts[1].startswith(("/snap/", "/var/snap/")):
			continue
		seen.add(parts[0])
		mount = parts[1].replace("\\040", " ")
		try:
			stat = statvfs(mount)
		except OSError:
			continue
		size = stat.f_blocks * stat.f_frsize
		if not size:
			continue
		free = stat.f_bavail * stat.f_frsize
		used = size - stat.f_bfree * stat.f_frsize
		found[mount] = {"used": round(100 * used / (used + free), 1) if used + free else 0, "size_gb": round(size / 1024 ** 3, 1),
						"free_gb": round(free / 1024 ** 3, 1)}
	return found


CONTAINER = Path("/run/systemd/container")
CPU_STAT = Path("/sys/fs/cgroup/cpu.stat")


CPU_READINGS = "cpu-usage.json"


def container_busy(window=1.0, stat=CPU_STAT, marker=CONTAINER, sleep=time.sleep, clock=time.time, state=None, keep=False):
	"""In a container (LXC): the CPUs it keeps busy, from its own cgroup's CPU time. Its /proc/loadavg is its node's,
	every container's and the node's own work in it (a quiet container on a busy node showed 126 %). Over the minutes
	since a reading the samples keep (state, written with keep): a second's showed Health's own reading, and the
	members' read through a master at once, as busy (91 % where Proxmox said 0.02 %). Over a second only before there
	is one. None outside a container, or where its cgroup is not read"""
	try:
		if marker.read_text().strip() != "lxc":
			return None
		def used():
			return int(next(line.split()[1] for line in stat.read_text().splitlines() if line.startswith("usage_usec ")))
		first, started = used(), clock()
	except (OSError, ValueError, StopIteration):
		return None
	if state is not None:
		path = Path(state) / CPU_READINGS
		readings = [item for item in read_json(path, []) if isinstance(item, dict) and isinstance(item.get("usec"), int) and isinstance(item.get("at"), (int, float))]
		# The newest at least half a minute old, and no more than a quarter of an hour
		earlier = next((item for item in reversed(readings) if 30 <= started - item["at"] <= 900 and item["usec"] <= first), None)
		if keep:
			write_json(path, [*readings[-2:], {"usec": first, "at": started}])
		if earlier:
			return round((first - earlier["usec"]) / 1e6 / (started - earlier["at"]), 2)
	try:
		sleep(window)
		second, ended = used(), clock()
	except (OSError, ValueError, StopIteration):
		return None
	return round(max(0, second - first) / 1e6 / max(ended - started, 1e-3), 2)


PROC_STAT = Path("/proc/stat")
CPU_STAT_READINGS = "cpu-stat.json"


def cpu_used(window=1.0, stat=PROC_STAT, sleep=time.sleep, clock=time.time, state=None, keep=False):
	"""The percent of all its CPUs' time spent working (user, nice, system, irq, softirq; not idle, waiting on a disk or
	taken by the host), as Proxmox measures a VM. Its load was shown instead: 0.18 on 2 CPUs said 9 % where Proxmox said
	1.2 %, as the load counts what waits on a disk and Harbor's own short jobs. Over the minutes since a reading the
	samples keep (state, written with keep), as container_busy; over a second only before there is one. None where
	/proc/stat is not read"""
	def used():
		fields = [int(value) for value in next(line for line in stat.read_text().splitlines() if line.startswith("cpu ")).split()[1:9]]
		fields += [0] * (8 - len(fields))
		user, nice, system, idle, iowait, irq, softirq, steal = fields
		busy = user + nice + system + irq + softirq
		return busy, busy + idle + iowait + steal
	def percent(before, after):
		spent = after[1] - before[1]
		return round(min(100.0, max(0.0, 100 * (after[0] - before[0]) / spent)), 1) if spent > 0 else None
	try:
		first, started = used(), clock()
	except (OSError, ValueError, StopIteration):
		return None
	if state is not None:
		path = Path(state) / CPU_STAT_READINGS
		readings = [item for item in read_json(path, []) if isinstance(item, dict) and all(isinstance(item.get(key), (int, float)) for key in ("busy", "total", "at"))]
		# The newest at least half a minute old, and no more than a quarter of an hour (none from before a reboot)
		earlier = next((item for item in reversed(readings) if 30 <= started - item["at"] <= 900 and item["busy"] <= first[0] and item["total"] < first[1]), None)
		if keep:
			write_json(path, [*readings[-2:], {"busy": first[0], "total": first[1], "at": started}])
		if earlier:
			return percent((earlier["busy"], earlier["total"]), first)
	try:
		sleep(window)
		return percent(first, used())
	except (OSError, ValueError, StopIteration):
		return None


def sample(now=None, state=None, keep=False):
	# The load: the work running or waiting, as the node has it; in a container the CPUs it keeps busy itself (load_kind)
	busy = container_busy(state=state, keep=keep)
	load = float(Path("/proc/loadavg").read_text().split()[0]) if busy is None else busy
	cpus = os.cpu_count() or 1
	# The CPU's tile and chart: the time its CPUs worked, in % of them all (in a container, of the CPUs it keeps busy)
	cpu = round(min(100.0, 100 * busy / cpus), 1) if busy is not None else cpu_used(state=state, keep=keep)
	return {"at": int(now or time.time()), "load": load, **({"load_kind": "busy"} if busy is not None else {}),
		**({"cpu": cpu} if cpu is not None else {}), "cpus": cpus, **memory(), "disks": disks()}


# ---- each site's memory and CPU
def environment_folders(web_root=WEB_ROOT, cgroup=CGROUP, units=UNITS):
	"""{unit: its folder}: each running service that is an environment in a site's folder (test-shop.dk, run from
	/var/www/shop.dk/_test), not named as a folder of its own in the web root: told by its unit file's WorkingDirectory"""
	root = Path(web_root)
	try:
		folders = {path.name.lower() for path in root.iterdir() if path.is_dir()}
		found = list(Path(cgroup).glob("*.service"))
	except OSError:
		return {}
	environments = {}
	for path in found:
		unit = path.name.removesuffix(".service")
		if unit.lower() in folders:
			continue
		try:
			text = (Path(units) / path.name).read_text(encoding="utf-8")
		except OSError:
			continue
		match = re.search(r"^WorkingDirectory=-?(\S+)\s*$", text, re.M)
		folder = Path(match.group(1)) if match else None
		if folder and folder != root and root in folder.parents and folder.is_dir():
			environments[unit] = folder
	return environments


def site_cgroups(web_root=WEB_ROOT, cgroup=CGROUP, units=UNITS):
	"""{unit: its cgroup folder}: each running service here that is a site's (named as its folder in /var/www), or an
	environment's in a site's folder (environment_folders)"""
	try:
		folders = {path.name.lower() for path in Path(web_root).iterdir() if path.is_dir()}
		found = list(Path(cgroup).glob("*.service"))
	except OSError:
		return {}
	environments = environment_folders(web_root, cgroup, units)
	return {path.name.removesuffix(".service"): path for path in found
			if path.name.removesuffix(".service").lower() in folders or path.name.removesuffix(".service") in environments}


def site_reading(path):
	"""[memory MB, cache MB, CPU seconds] of a service's cgroup: what it holds itself (anon and shared memory, which the
	kernel cannot drop), the files it read kept in the page cache (given back whenever a program needs the room), and
	the CPU time it has used since it started"""
	memory = {}
	for line in (Path(path) / "memory.stat").read_text().splitlines():
		key, _, value = line.partition(" ")
		if key in ("anon", "file", "shmem"):
			memory[key] = int(value)
	cpu = 0
	for line in (Path(path) / "cpu.stat").read_text().splitlines():
		if line.startswith("usage_usec "):
			cpu = int(line.split()[1])
	mib = 1024 * 1024
	return [round((memory.get("anon", 0) + memory.get("shmem", 0)) / mib), round(max(0, memory.get("file", 0) - memory.get("shmem", 0)) / mib),
			round(cpu / 1e6, 1)]


def sites_now(web_root=WEB_ROOT, cgroup=CGROUP):
	"""{unit: [memory MB, cache MB, CPU seconds]} of every site running here"""
	found = {}
	for unit, path in site_cgroups(web_root, cgroup).items():
		try:
			found[unit] = site_reading(path)
		except (OSError, ValueError, IndexError):
			continue
	return found


def site_disk(web_root=WEB_ROOT, run=subprocess.run, environments=None):
	"""{folder or unit: MB} of each site's folder in the web root, and of each environment in a site's folder (by its
	unit), as du counts it (on its own file system, at the lowest CPU and disk priority, so the sites do not feel it): an
	environment's taken out of its site's, so neither is counted twice. One du cannot read is left out"""
	try:
		folders = {path.name: path for path in Path(web_root).iterdir() if path.is_dir() and not path.is_symlink()}
	except OSError:
		return {}
	environments = environment_folders(web_root) if environments is None else environments
	found = {}
	for name, folder in sorted({**folders, **environments}.items()):
		try:
			result = run(["nice", "-n", "19", "ionice", "-c", "3", "du", "-smx", str(folder)], capture_output=True, text=True, timeout=600)
			found[name] = int(result.stdout.split()[0])
		except (OSError, subprocess.SubprocessError, ValueError, IndexError):
			continue
	for unit, folder in environments.items():
		site = next((name for name, path in folders.items() if path in Path(folder).parents), None)
		if unit in found and site in found:
			found[site] = max(0, found[site] - found[unit])
	return found


def cpu_percent(before, after, seconds):
	"""The CPU a site used between two readings of its CPU seconds, as top tells it: 100 is one CPU in full (a share of
	the whole server would be 0 on one of 128); None where it cannot be told (restarted in between, which starts its
	count again, or too long between them)"""
	if before is None or seconds <= 0 or seconds > SITE_GAP or after < before:
		return None
	return round(100 * (after - before) / seconds, 1)


def site_sample(previous, readings, now, cpus):
	"""A sample of the sites: each [memory MB, cache MB, CPU seconds, CPU percent since the sample before]"""
	before = previous.get("sites", {}) if isinstance(previous, dict) else {}
	seconds = now - previous.get("at", 0) if isinstance(previous, dict) else 0
	sites = {}
	for unit, (ram, cache, cpu) in readings.items():
		old = before.get(unit)
		sites[unit] = [ram, cache, cpu, cpu_percent(old[2] if isinstance(old, list) and len(old) > 2 else None, cpu, seconds)]
	return {"at": now, "cpus": cpus, "sites": sites}


def site_overview(samples, readings, now):
	"""Each site: its memory and cache now, its CPU over the last 5 minutes (100 is one CPU), and the most of each (and its average CPU)
	over the last 24 hours and 7 days, with the most of each hour of the last 24 for a small chart. The most memory first"""
	samples = sorted((item for item in samples if isinstance(item, dict) and isinstance(item.get("sites"), dict)), key=lambda item: item.get("at", 0))
	latest = samples[-1] if samples else {}
	found = []
	for unit, (ram, cache, _) in readings.items():
		points = [(item["at"], item["sites"][unit]) for item in samples if isinstance(item["sites"].get(unit), list) and len(item["sites"][unit]) > 3]
		day = [(at, value) for at, value in points if at > now - 86400]
		cpus_day = [value[3] for _, value in day if value[3] is not None]
		cpus_week = [value[3] for _, value in points if value[3] is not None]
		hours = []
		for hour in range(24):
			start = now - (24 - hour) * 3600
			within = [value for at, value in day if start < at <= start + 3600]
			cpu = [value[3] for value in within if value[3] is not None]
			hours.append([max(value[0] for value in within), max(cpu) if cpu else None] if within else None)
		last = latest.get("sites", {}).get(unit) if latest else None
		found.append({"unit": unit, "ram_mb": ram, "cache_mb": cache,
					  "cpu": last[3] if isinstance(last, list) and len(last) > 3 and now - latest.get("at", 0) <= SITE_GAP else None,
					  "ram_peak_day": max([value[0] for _, value in day] + [ram]), "ram_peak_week": max([value[0] for _, value in points] + [ram]),
					  "cpu_peak_day": max(cpus_day) if cpus_day else None, "cpu_avg_day": round(sum(cpus_day) / len(cpus_day), 1) if cpus_day else None,
					  "cpu_peak_week": max(cpus_week) if cpus_week else None, "since": points[0][0] if points else None, "hours": hours})
	return sorted(found, key=lambda item: (-item["ram_mb"], item["unit"]))


def sites_disk(state=STATE, web_root=WEB_ROOT):
	"""{folder or unit: {disk_mb, disk_total_mb}}: each folder's size as last measured (within the hour), for a site
	that runs no service of its own (a static one, Apache serves it) and so has no memory or CPU of its own"""
	disk = read_json(Path(state) / "sites-disk.json", {})
	try:
		found = os.statvfs(web_root)
		total = round(found.f_blocks * found.f_frsize / 1024 / 1024)
	except OSError:
		total = None
	return {name.lower(): {"disk_mb": size, "disk_total_mb": total} for name, size in ((disk.get("sites") or {}).items() if isinstance(disk, dict) else [])}


def sites_latest(state=STATE, web_root=WEB_ROOT, cgroup=CGROUP):
	"""{unit: {ram_mb, cache_mb, cpu}}: each site's memory now and its CPU over the last 5 minutes, for its card (light:
	the last sample's CPU alone, not the 7 days)"""
	latest = read_json(Path(state) / "sites-latest.json", {})
	fresh = isinstance(latest, dict) and time.time() - latest.get("at", 0) <= SITE_GAP
	# Its folder on disk, as last measured (within the hour)
	disk = read_json(Path(state) / "sites-disk.json", {})
	disk = {name.lower(): size for name, size in (disk.get("sites") or {}).items()} if isinstance(disk, dict) else {}
	# What each is measured against on its card: the server's memory and CPUs, and the disk its folder is on
	try:
		total_mb = memory()["memory_mb"]
	except (OSError, ValueError, KeyError):
		total_mb = None
	try:
		found = os.statvfs(web_root)
		disk_total_mb = round(found.f_blocks * found.f_frsize / 1024 / 1024)
	except OSError:
		disk_total_mb = None
	return {unit: {"ram_mb": ram, "cache_mb": cache,
				   "cpu": latest["sites"].get(unit, [None] * 4)[3] if fresh and isinstance(latest.get("sites"), dict) else None,
				   "disk_mb": disk.get(unit.lower()), "total_mb": total_mb, "disk_total_mb": disk_total_mb, "cpus": os.cpu_count()}
			for unit, (ram, cache, _) in sites_now(web_root, cgroup).items()}


# ---- the OS updates
def package_installed(name):
	found = subprocess.run(["dpkg-query", "-W", "-f=${Status}", name], capture_output=True, text=True)
	return found.returncode == 0 and "install ok installed" in found.stdout


def unattended(path=AUTO_UPGRADES):
	"""Whether unattended-upgrades installs the security updates by itself"""
	try:
		text = path.read_text(encoding="utf-8")
	except OSError:
		return False
	return bool(re.search(r'APT::Periodic::Unattended-Upgrade\s+"1"', text)) and package_installed("unattended-upgrades")


def updates(now=None):
	"""The updates waiting: {count, security, packages: [{name, version, security}], reboot, reboot_packages,
	unattended, checked}. From apt's lists as they are (apt's own timer refreshes them)."""
	listed = subprocess.run(["apt-get", "-s", "-o", "Debug::NoLocking=1", "dist-upgrade"], capture_output=True, text=True, timeout=120)
	packages = []
	for line in listed.stdout.splitlines():
		found = re.match(r"^Inst (\S+) (?:\[[^\]]*\] )?\((\S+) (.*?)\)", line)
		if found:
			packages.append({"name": found.group(1), "version": found.group(2), "security": "-security" in found.group(3)})
	return {"count": len(packages), "security": sum(1 for item in packages if item["security"]), "packages": packages[:300],
			**reboot_state(), "unattended": unattended(), "checked": int(now or time.time())}


def reboot_state():
	"""Whether the server asks to be rebooted, and after which packages: {reboot, reboot_packages}"""
	try:
		reboot_packages = sorted(set(Path(str(REBOOT) + ".pkgs").read_text().split()))
	except OSError:
		reboot_packages = []
	return {"reboot": REBOOT.exists(), "reboot_packages": reboot_packages}


# ---- what is wrong
def problems(current, found_updates, settings, before=None):
	"""{key: why} of what crossed its limit: a disk by its mount (disk:/), memory, swap, updates, reboot"""
	before = before or {}
	wrong = {}
	for mount, disk in (current.get("disks") or {}).items():
		if settings["disk"] and disk["used"] >= settings["disk"]:
			wrong[f"disk:{mount}"] = f"{mount} is {disk['used']:g} % full, {disk['free_gb']:g} GB free"
	if settings["memory"] and current.get("memory", 0) >= settings["memory"]:
		# A moment's peak is not told: memory past its limit twice in a row is
		if before.get("memory_high") or "memory" in before.get("open", {}):
			wrong["memory"] = f"{current['memory']:g} % of {current['memory_mb'] / 1024:.1f} GB used"
	if settings["swap"] and current.get("swap") is not None and current["swap"] >= settings["swap"]:
		wrong["swap"] = f"{current['swap']:g} % of {current['swap_mb'] / 1024:.1f} GB swap used"
	if found_updates:
		count = found_updates["security"] if settings["updates"] == "security" else found_updates["count"] if settings["updates"] == "any" else 0
		if count:
			kind = "security update" if settings["updates"] == "security" else "update"
			wrong["updates"] = f"{count} {kind}{'' if count == 1 else 's'} waiting" + ("" if found_updates["unattended"] else ", and they are not installed by themselves")
		if settings["reboot"] and found_updates["reboot"]:
			names = ", ".join(found_updates["reboot_packages"][:5])
			wrong["reboot"] = "The server asks to be rebooted" + (f" after updating {names}" if names else "")
	return wrong


def check_of(key):
	return key.split(":", 1)[0]


def run(state=STATE, now=None, settings=None, sender=None, current=None, read_updates=None, read_sites=None, read_disk=None):
	"""A sample (kept 7 days), the sites' memory and CPU (and their folders on disk once an hour), the updates once an hour, and a mail of what crossed its limit
	or is fine again"""
	now = int(now or time.time())
	Path(state).mkdir(parents=True, exist_ok=True)
	with open(Path(state) / "lock", "w") as lock:
		fcntl.flock(lock, fcntl.LOCK_EX)
		current = current or sample(now, state=state, keep=True)
		samples = [item for item in read_json(Path(state) / "samples.json", []) if isinstance(item, dict) and item.get("at", 0) > now - KEEP]
		samples.append(current)
		write_json(Path(state) / "samples.json", samples)
		# The sites' own: kept apart, as the overview's samples are read every time Health is opened
		try:
			kept = [item for item in read_json(Path(state) / "sites.json", []) if isinstance(item, dict) and item.get("at", 0) > now - KEEP]
			taken = site_sample(kept[-1] if kept else None, (read_sites or sites_now)(), now, current.get("cpus") or os.cpu_count() or 1)
			kept.append(taken)
			write_json(Path(state) / "sites.json", kept)
			write_json(Path(state) / "sites-latest.json", taken)
		except OSError as exc:
			print(f"The sites' memory and CPU could not be read: {exc}", file=sys.stderr)
		# Their folders on disk, once an hour
		measured = read_json(Path(state) / "sites-disk.json", {})
		if not isinstance(measured, dict) or "at" not in measured or now - measured["at"] >= DISK_EVERY:
			try:
				write_json(Path(state) / "sites-disk.json", {"at": now, "sites": (read_disk or site_disk)()})
			except OSError as exc:
				print(f"The sites' folders could not be measured: {exc}", file=sys.stderr)
		found = read_json(Path(state) / "updates.json", None)
		if not isinstance(found, dict) or now - found.get("checked", 0) >= UPDATES_EVERY:
			try:
				found = (read_updates or updates)(now)
				write_json(Path(state) / "updates.json", found)
			except (OSError, subprocess.SubprocessError) as exc:
				print(f"The updates could not be read: {exc}", file=sys.stderr)
		# Rebooted since they were read (or asked to be by an update meanwhile): said at the next sample, not up to an
		# hour later at the next reading of apt's lists
		elif bool(found.get("reboot")) != REBOOT.exists():
			found = {**found, **reboot_state()}
			write_json(Path(state) / "updates.json", found)
		settings = settings or load_settings()
		saved = read_json(Path(state) / "alerts.json", {})
		opened = saved.get("open") if isinstance(saved.get("open"), dict) else {}
		wrong = problems(current, found, settings, saved)
		if "updates" in wrong and settings["updates"] == "security" and isinstance(found, dict) and found.get("unattended"):
			saved["updates_since"] = saved.get("updates_since") or now
			if now - saved["updates_since"] < UNATTENDED_GRACE and "updates" not in opened:
				wrong.pop("updates")
		elif "updates" not in wrong:
			saved.pop("updates_since", None)
		saved["memory_high"] = bool(settings["memory"] and current.get("memory", 0) >= settings["memory"])
		started = {key: why for key, why in wrong.items() if key not in opened}
		solved = {key: value for key, value in opened.items() if key not in wrong}
		opened = {key: {"why": why, "since": opened.get(key, {}).get("since", now)} for key, why in wrong.items()}
		saved["open"] = opened
		to = mailer().recipients(settings["emails"]) if (started or solved) and settings["enabled"] else []
		if to:
			try:
				mail = mailer()
				host = socket.gethostname()
				(sender or mail.send)(mail.load_mail(), to, subject(started, solved, host),
									  text_body(started, solved, opened, host), html=html_body(started, solved, opened, host, now, current))
				saved.pop("mail_error", None)
			except Exception as exc:  # noqa: BLE001  (smtplib, ssl and socket each have their own)
				saved["mail_error"] = {"at": now, "error": mailer().failure(exc)}
				print(f"The health alert could not be sent: {exc}", file=sys.stderr)
		write_json(Path(state) / "alerts.json", saved)
	return wrong


# ---- the mail
def stamp(at):
	return datetime.fromtimestamp(at).strftime("%d.%m.%Y %H:%M")


def name_of(key):
	return f"{CHECKS['disk']}: {key.split(':', 1)[1]}" if key.startswith("disk:") else CHECKS[key]


def subject(started, solved, host):
	if started:
		names = [name_of(key) for key in started]
		return f"[{host}] \U0001F534 {names[0]}" + (f" and {len(names) - 1} more" if len(names) > 1 else "")
	names = [name_of(key) for key in solved]
	return f"[{host}] ✅ Fine again: {names[0]}" + (f" and {len(names) - 1} more" if len(names) > 1 else "")


def text_body(started, solved, opened, host):
	lines = [f"The health of {host}.", ""]
	lines += [f"Needs someone: {name_of(key)}: {why}" for key, why in started.items()]
	lines += [f"Fine again: {name_of(key)} (was: {value['why']})" for key, value in solved.items()]
	rest = [key for key in opened if key not in started]
	if rest:
		lines += ["", "Still:"] + [f"  {name_of(key)}: {opened[key]['why']} (since {stamp(opened[key]['since'])})" for key in rest]
	elif not opened:
		lines += ["", "Everything is fine now."]
	return "\n".join(lines) + "\n"


def html_body(started, solved, opened, host, now, current=None):
	mail = mailer()
	esc, row, section = mail.esc, mail.row, mail.section
	tone = lambda key: "amber" if check_of(key) in ("updates", "reboot") else "red"
	title = lambda key: f'<span class="tx">{esc(name_of(key))}</span>'
	sections = []
	if started:
		sections.append(section("Needs someone", "".join(row(tone(key), CHECKS[check_of(key)], title(key), why, f"Since {stamp(opened[key]['since'])}")
														  for key, why in started.items()), len(started)))
	if solved:
		sections.append(section("Fine again", "".join(row("green", "Fine again", title(key), f"Was: {value['why']}",
														  f"It lasted {mail.duration(now - value['since'])}") for key, value in solved.items()), len(solved)))
	rest = [key for key in opened if key not in started]
	if rest:
		sections.append(section("Still", "".join(row(tone(key), CHECKS[check_of(key)], title(key), opened[key]["why"], f"Since {stamp(opened[key]['since'])}")
												 for key in rest), len(rest)))
	if current:
		parts = [f"Memory {current.get('memory', 0):g} %"] + ([f"swap {current['swap']:g} %"] if current.get("swap") is not None else []) + \
			[f"{mount} {disk['used']:g} %" for mount, disk in (current.get("disks") or {}).items()] + [f"load {current.get('load', 0):g}"]
		sections.append(section("Now", f'<div class="mu" style="font-size:13px;line-height:20px;color:#6b7280">{esc(" · ".join(parts))}</div>'))
	heading = (name_of(next(iter(started))) if len(started) == 1 else f"{len(started)} things need someone") if started \
		else (f"{name_of(next(iter(solved)))}: fine again" if len(solved) == 1 else f"{len(solved)} things are fine again")
	lead = f"{len(opened)} thing{' needs' if len(opened) == 1 else 's need'} someone now." if opened else "Everything is fine now."
	footer = (f"The health of <strong>{esc(host)}</strong>, checked every 5 minutes. Sent {stamp(now)}. What is watched and who is mailed is "
			  "chosen under Settings, Notifications in Harbor.")
	return mail.page(host, ("red" if any(tone(key) == "red" for key in opened) else "amber") if opened else "green", heading, lead, sections, footer, "Server health")


def test_mail(emails, state=STATE, sender=None, now=None, current=None):
	"""How the server is now, by the limits saved, mailed to the addresses given. Nothing is kept but whether the alerts
	can be sent: the last one's error is gone once a test is, or says why the test was not"""
	settings = validate_settings({**load_settings(), "enabled": True, "emails": emails})
	now = int(now or time.time())
	host = socket.gethostname()
	current = current or sample(now)
	wrong = problems(current, read_json(Path(state) / "updates.json", None), settings, {"memory_high": True})
	opened = {key: {"why": why, "since": now} for key, why in wrong.items()}
	mail = mailer()
	html = html_body(wrong, {}, opened, host, now, current) if wrong else mail.page(
		host, "blue", "Test: everything is fine", "A test of the health alerts: this is how they look. Nothing was kept.",
		[], f"The health of <strong>{mail.esc(host)}</strong>. Sent {stamp(now)}.", "Test: server health")
	subject_text = f"[{host}] TEST: server health, {len(wrong)} thing{'' if len(wrong) == 1 else 's'} past its limit"
	body = "A test of the health alerts: this is how they look.\n\n" + text_body(wrong, {}, opened, host)
	error = ""
	to = mail.recipients(settings["emails"])
	try:
		(sender or mail.send)(mail.load_mail(), to, subject_text, body, html=html)
	except Exception as exc:  # noqa: BLE001
		error = f"Not sent: {mail.failure(exc)}"
	mail_tried(Path(state) / "alerts.json", now, error)
	return {"subject": subject_text, "body": body, "to": to if not error else [], "error": error}


def mail_tried(path, now, error):
	"""A test sent: the last alert's error gone. One not sent: its error the last (only where alerts are kept already)"""
	saved = read_json(path, None)
	if not isinstance(saved, dict) or not error and "mail_error" not in saved:
		return
	if error:
		saved["mail_error"] = {"at": int(now), "error": error.removeprefix("Not sent: ")}
	else:
		saved.pop("mail_error", None)
	try:
		write_json(path, saved)
	except OSError:
		pass


# ---- what the admin shows
def open_now(opened, current, settings):
	"""The open alerts as it is now: a disk, memory or swap that is fine again (a disk made bigger) is not shown as wrong
	until the next run, minutes later, and one still wrong says what it is now. Only shown: the run closes and mails them"""
	wrong = problems(current, None, settings, {"memory_high": True})
	shown = {}
	for key, value in opened.items():
		if check_of(key) not in ("disk", "memory", "swap"):
			shown[key] = value
		elif key in wrong:
			shown[key] = {**value, "why": wrong[key]}
	return shown


def overview(state=STATE):
	saved = read_json(Path(state) / "alerts.json", {})
	current, settings = sample(state=state), load_settings()
	return {"now": current, "samples": read_json(Path(state) / "samples.json", []), "updates": read_json(Path(state) / "updates.json", None),
			"sites": site_overview(read_json(Path(state) / "sites.json", []), sites_now(), int(time.time())),
			"open": open_now(saved.get("open") or {}, current, settings), "mail_error": saved.get("mail_error"), "installed": CRON.is_file(), "settings": settings}


def install(cron=CRON):
	script = Path(__file__).resolve()
	release = re.fullmatch(r"/opt/harbor/releases/[^/]+/(.+)", str(script))
	if release:
		script = Path("/opt/harbor/current") / release[1]
	if re.search(r"[\s%\"]", str(script)):
		raise ValueError("The cron job needs a path without spaces, quotes or percent signs")
	cron.write_text("SHELL=/bin/sh\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
					f'*/5 * * * * root /usr/bin/python3 "{script}" --run 2>&1 | /usr/bin/logger -t vns-health\n', encoding="utf-8")
	cron.chmod(0o644)


def turn_on_unattended():
	"""unattended-upgrades installed and on, for the security updates (Ubuntu's own defaults for which)"""
	env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
	if not package_installed("unattended-upgrades"):
		subprocess.run(["apt-get", "install", "-y", "unattended-upgrades"], check=True, env=env)
	AUTO_UPGRADES.write_text('APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n', encoding="utf-8")


def main():
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--run", action="store_true")
	parser.add_argument("--json", action="store_true")
	parser.add_argument("--updates", action="store_true")
	parser.add_argument("--install", action="store_true")
	parser.add_argument("--unattended", action="store_true")
	parser.add_argument("--test", nargs="+", metavar="EMAIL")
	args = parser.parse_args()
	if args.install:
		install()
	elif args.run:
		run()
	elif args.updates:
		write_json(STATE / "updates.json", updates())
		# The alerts read again with them (Updates waiting gone once nothing waits), not at the next sample
		run()
		print(json.dumps(read_json(STATE / "updates.json", {})))
	elif args.unattended:
		turn_on_unattended()
		write_json(STATE / "updates.json", updates())
		run()
	elif args.json:
		print(json.dumps(overview()))
	elif args.test:
		try:
			print(json.dumps(test_mail(args.test)))
		except ValueError as exc:
			print(json.dumps({"error": str(exc)}))
	else:
		parser.print_help()
		return 2
	return 0


if __name__ == "__main__":
	sys.exit(main())
