"""Every site's service given its own process space (PrivatePIDs, 1.0.293), as new ones are made: all sites run as
www-data, and without it one could signal another's processes by guessing their ids. A drop-in (vns-pids.conf), so
the service file is not rewritten and deleting the drop-in takes it off. Not restarted: it counts from each site's
next start (a publish, a restart). Run by every update; harmless to repeat.

    python3 private_pids.py [--dry-run]
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

SERVICES = Path(os.environ.get("VNS_SYSTEMD_DIR", "/etc/systemd/system"))
DROP_IN = "vns-pids.conf"
# Systemd has had PrivatePIDs since 257 (Ubuntu 26.04 has 259)
SINCE = 257
TEXT = "# Made by Harbor: its own process space, PID 1 there, other sites' processes unseen (delete this file to take it off)\n[Service]\nPrivatePIDs=yes\n"


def systemd_version(run=subprocess.run):
	try:
		found = re.match(r"systemd (\d+)", run(["systemctl", "--version"], capture_output=True, text=True).stdout or "")
	except OSError:
		return 0
	return int(found.group(1)) if found else 0


def site_services(folder):
	"""The sites' services here: those Harbor sandboxes in a root of their own (sites and their environments; not the
	admin site or anything else)"""
	for path in sorted(folder.glob("*.service")):
		try:
			text = path.read_text(encoding="utf-8", errors="replace")
		except OSError:
			continue
		if path.is_file() and re.search(r"(?m)^RootDirectory=/var/lib/vns-roots/", text):
			yield path, text


def apply(folder=None, dry_run=False):
	"""The drop-in put on every site's service that has neither it nor PrivatePIDs of its own: the units changed"""
	folder = Path(folder or SERVICES)
	changed = []
	for path, text in site_services(folder):
		drop_in = folder / f"{path.name}.d" / DROP_IN
		if re.search(r"(?m)^PrivatePIDs=", text) or drop_in.is_file():
			continue
		changed.append(path.name[:-len(".service")])
		if dry_run:
			continue
		drop_in.parent.mkdir(exist_ok=True)
		drop_in.write_text(TEXT, encoding="utf-8")
	return changed


def main(argv=None, run=subprocess.run):
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	parser.add_argument("--dry-run", action="store_true", help="only say which services would get it")
	args = parser.parse_args(argv)
	version = systemd_version(run)
	if version < SINCE:
		print(f"systemd {version or 'unknown'} has no PrivatePIDs (from {SINCE}): the sites' services are left as they are.")
		return 0
	changed = apply(dry_run=args.dry_run)
	for unit in changed:
		print(f"{unit}: {'would get' if args.dry_run else 'gets'} its own process space from its next start.")
	if changed and not args.dry_run:
		run(["systemctl", "daemon-reload"], check=False)
	if not changed:
		print("Every site's service has its own process space.")
	return 0


if __name__ == "__main__":
	sys.exit(main())
