"""What Harbor is working on now: a site being published, restarted, moved and the like does not answer meanwhile, which is
not a problem to mail about (keep_alive.py). Each piece of work has a small file in /run/harbor-working, named by the site
it is on: its folder's service, or site/environment for an environment on another server. While the program runs it is
work, and for a few minutes after, as the site starts. One that was killed is not."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import time
import urllib.parse

FOLDER = Path("/run/harbor-working")
# After the work: an Umbraco site's first start takes minutes
GRACE = 5 * 60
# Work that never ends is stuck: the site is then reported as any other
LONGEST = 2 * 60 * 60


def marker(name, who, folder=None):
	return (folder or FOLDER) / f"{urllib.parse.quote(name, safe='')}@{who}"


def write(path, data):
	path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
	temporary = path.with_name(f".{path.name}")
	temporary.write_text(json.dumps(data) + "\n", encoding="utf-8")
	os.replace(temporary, path)


@contextmanager
def on(names, folder=None, clock=time.time):
	"""Work on these, as long as the block runs. Never in the way of the work: a mark that cannot be written is left out"""
	paths = [marker(name, os.getpid(), folder) for name in names]

	def mark(data):
		for path in paths:
			try:
				write(path, data)
			except OSError:
				pass
	mark({"pid": os.getpid(), "since": int(clock())})
	try:
		yield
	finally:
		mark({"until": int(clock()) + GRACE})


def alive(pid):
	try:
		os.kill(pid, 0)
	except ProcessLookupError:
		return False
	except (PermissionError, OverflowError):
		pass
	return True


def busy(name, folder=None, now=None):
	"""Whether this is worked on now, or was until a moment ago. Marks that are over are cleared away"""
	now = now or time.time()
	found = False
	start = urllib.parse.quote(name, safe="") + "@"
	try:
		paths = [path for path in (folder or FOLDER).iterdir() if path.name.startswith(start)]
	except OSError:
		return False
	for path in paths:
		try:
			data = json.loads(path.read_text(encoding="utf-8"))
			over = now > data["until"] if "until" in data else now - data["since"] > LONGEST or not alive(data["pid"])
		except FileNotFoundError:
			continue
		except (OSError, ValueError, KeyError, TypeError):
			over = True
		if not over:
			found = True
			continue
		try:
			path.unlink()
		except OSError:
			pass
	return found


def shell(unit, seconds):
	"""The same mark from a script run where the site is, also on another server: worked on for so long from now"""
	path = marker(unit, "publish")
	return (f"mkdir -p {FOLDER} 2>/dev/null && printf '{{\"until\": %d}}\\n' \"$(($(date +%s) + {int(seconds)}))\" "
	        f"2>/dev/null >'{path}' || true\n")
