"""The country database the admin keeps countries out with (lib/geoip.py: DB-IP Lite, CC BY 4.0), fetched and kept
up to date: harbor server geoip fetches it now, and a job fetches it again early each month while any country or
region is kept out.

  /var/lib/harbor/geoip/dbip-country-lite.mmdb   the database
  /etc/cron.d/vns-geoip                          the monthly job
"""
import socket

from harbor.core.paths import BIN, LIB
from harbor.core.system import Stop

CRON = "/etc/cron.d/vns-geoip"
LOG = "/var/log/harbor-geoip.log"


def module():
	import importlib.util
	spec = importlib.util.spec_from_file_location("harbor_geoip", LIB / "geoip.py")
	found = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(found)
	return found


def cron_text():
	"""On the 3rd of each month (DB-IP's database is out by then), at a minute of the server's own"""
	minute = sum(socket.gethostname().encode()) % 60
	return ("SHELL=/bin/sh\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
	        f"{minute} 5 3 * * root /usr/bin/python3 {BIN} server geoip >> {LOG} 2>&1\n")


def update(system, job=True):
	"""The database fetched now, and the monthly job in place (job=False: taken away, the database kept)"""
	cron = system.path(CRON)
	if not job:
		cron.unlink(missing_ok=True)
		system.say("The country database is no longer fetched each month.")
		return
	system.plan(["Fetch the country database (DB-IP Lite)"])
	system.step("Fetch the country database (DB-IP Lite)")
	geoip = module()
	try:
		month = geoip.update(system.path(str(geoip.FOLDER)))
	except (OSError, ValueError) as exc:
		raise Stop(str(exc)) from None
	cron.parent.mkdir(parents=True, exist_ok=True)
	cron.write_text(cron_text(), encoding="utf-8")
	system.say(f"The country database of {month} is in place, fetched again each month. {geoip.ATTRIBUTION} ({geoip.ATTRIBUTION_URL}).")
