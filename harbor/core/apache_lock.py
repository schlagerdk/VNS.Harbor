"""One change to Apache at a time on a server, and Apache never left stopped by a reload (1.0.187).

Sites made at once on prod-01 took Apache down: acme.sh --issue --apache copies apache2.conf aside, adds an Alias to it,
reloads and writes the copy back, and another site's reload read the file half written ("No MPM loaded"): Apache's
main process ended, and every reload after it was refused. Everything that changes or reloads Apache therefore holds
one lock on the server (a file, flock), whoever runs it: Harbor here (System.run), a script sent from another server
(SHELL, put before it), the admin. One waits for the other, seconds as a rule. After a reload or restart Apache runs:
when it does not, it is started again and said so.
"""
from contextlib import contextmanager, nullcontext
import fcntl
import functools
import os
import subprocess
import threading
import time

LOCK = "/run/lock/harbor-apache.lock"
# A certificate's validation, or a renewal of many, can take minutes: longer than this is something wrong
WAIT = 900
TOOLS = {"apache2ctl", "apachectl", "a2ensite", "a2dissite", "a2enmod", "a2dismod", "a2enconf", "a2disconf", "acme.sh"}
RELOADS = {"reload", "restart", "reload-or-restart", "try-reload-or-restart", "try-restart"}
WAITING = "Waiting for another change to Apache on this server to finish"
STOPPED = "Apache had stopped: it is started again"

_held = threading.local()


def reloads(argv):
	"""systemctl reload or restart of apache2"""
	argv = [str(item) for item in argv]
	return len(argv) > 2 and os.path.basename(argv[0]) == "systemctl" and argv[1] in RELOADS \
		and any(item in ("apache2", "apache2.service") for item in argv[2:])


def touches(argv):
	"""Whether a program changes Apache (its configs, modules, certificates) or reloads it"""
	return bool(argv) and (os.path.basename(str(argv[0])) in TOOLS or reloads(argv))


@contextmanager
def held(path=LOCK, wait=WAIT, waiting=None):
	"""The lock, for as long as the block runs. A thread that holds it already goes on (a reload within a change).
	waiting() is called once when another holds it, so the one waiting is told why nothing happens"""
	if getattr(_held, "depth", 0):
		_held.depth += 1
		try:
			yield
		finally:
			_held.depth -= 1
		return
	os.makedirs(os.path.dirname(path), exist_ok=True)
	handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
	try:
		told = False
		deadline = time.monotonic() + wait
		while True:
			try:
				fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
				break
			except BlockingIOError:
				if time.monotonic() > deadline:
					raise TimeoutError(f"Another change to Apache on this server has gone on for more than {wait // 60} minutes ({path}).") from None
				if not told and waiting:
					waiting()
				told = True
				time.sleep(0.5)
		_held.depth = 1
		try:
			yield
		finally:
			_held.depth = 0
			fcntl.flock(handle, fcntl.LOCK_UN)
	finally:
		os.close(handle)


def _code(argv):
	return subprocess.run(argv, capture_output=True, check=False).returncode


def active(run=None):
	"""Whether Apache runs"""
	return (run or _code)(["systemctl", "is-active", "--quiet", "apache2"]) == 0


def ensure_running(run=None, said=None):
	"""After a reload or restart of an Apache that ran: running, else started again (said with said()). Whether it
	runs. run(argv) gives the return code (subprocess by default, a test's own otherwise)"""
	run = run or _code
	if active(run):
		return True
	if said:
		said(STOPPED)
	run(["systemctl", "start", "apache2"])
	return active(run)


def change(function):
	"""A function that changes Apache (a site's config, its certificate) whole under the lock: from its first write to
	its reload, no other change or reload on the server in between. function(system, ...)"""
	@functools.wraps(function)
	def locked(system, *args, **kwargs):
		with getattr(system, "apache_change", nullcontext)():
			return function(system, *args, **kwargs)
	return locked


def locked_run(argv, run, waiting=None, stopped=None):
	"""run() with the lock when the program changes or reloads Apache, and Apache running after a reload. waiting(text)
	says why it waits, stopped(text) that Apache had stopped"""
	if not touches(argv):
		return run()
	with held(waiting=(lambda: waiting(WAITING)) if waiting else None):
		# One stopped on purpose is not started by a reload
		ran = reloads(argv) and active()
		result = run()
		if ran:
			ensure_running(said=stopped)
		return result


# Put before a script sent to run as root on a server (remote_exec, an environment's run_script): its Apache commands,
# and a sourced common.sh's (sudo apache2ctl…), hold the same lock as Harbor's own. acme.sh, run by its path, is run
# with harbor_apache in front. HARBOR_APACHE_LOCKED: inside the lock already, as a script run from a locked one
SHELL = r'''# ---- Harbor: one change to Apache at a time on this server, and Apache never left stopped (harbor/core/apache_lock.py)
harbor_apache() {
	if [[ -n ${HARBOR_APACHE_LOCKED:-} ]] || ! command -v flock >/dev/null 2>&1; then
		command "$@"
		return
	fi
	mkdir -p /run/lock 2>/dev/null || true
	HARBOR_APACHE_LOCKED=1 flock -w 900 /run/lock/harbor-apache.lock "$@"
}
apache2ctl() { harbor_apache apache2ctl "$@"; }
apachectl() { harbor_apache apachectl "$@"; }
a2ensite() { harbor_apache a2ensite "$@"; }
a2dissite() { harbor_apache a2dissite "$@"; }
a2enmod() { harbor_apache a2enmod "$@"; }
a2dismod() { harbor_apache a2dismod "$@"; }
a2enconf() { harbor_apache a2enconf "$@"; }
a2disconf() { harbor_apache a2disconf "$@"; }
systemctl() {
	if [[ ${1:-} =~ ^(reload|restart|reload-or-restart|try-reload-or-restart|try-restart)$ && " ${*:2} " =~ \ apache2(\.service)?\  ]]; then
		local status=0 ran=0
		command systemctl is-active --quiet apache2 && ran=1
		harbor_apache systemctl "$@" || status=$?
		if ((ran)) && ! command systemctl is-active --quiet apache2; then
			echo "Apache had stopped: it is started again" >&2
			harbor_apache systemctl start apache2 || true
		fi
		return ${status}
	fi
	command systemctl "$@"
}
sudo() {
	case ${1:-} in
		apache2ctl | apachectl | a2ensite | a2dissite | a2enmod | a2dismod | a2enconf | a2disconf | systemctl)
			if [[ ${EUID} -eq 0 ]]; then "$@"; else command sudo "$@"; fi ;;
		*) command sudo "$@" ;;
	esac
}
# ----
'''


def with_shell(script):
	"""A script to run as root on a server, with SHELL before it"""
	return SHELL + script
