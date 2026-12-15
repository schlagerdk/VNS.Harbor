"""A publish said to the history of the folder it writes to (lib/site_history.py, Changes), by the publish itself, so it
is so however it was started: from the admin, the command line, or a developer's machine. What it puts there is the
publish's, not a change made on the site."""
from contextlib import contextmanager
import subprocess
import sys

from harbor.core.paths import LIB


def site_history():
	if str(LIB) not in sys.path:
		sys.path.insert(0, str(LIB))
	import site_history as module
	return module


@contextmanager
def during_publish(system, folder):
	"""Never in the way of the publish: a history that cannot be written is left as it is"""
	marked = ""
	try:
		marked = site_history().publish_starts(str(system.path(folder)))
	except (OSError, ValueError, ImportError, subprocess.SubprocessError) as error:
		system.say(f"Its Changes was not told of the publish: {error}")
	try:
		yield
	finally:
		if marked:
			try:
				site_history().publishing(marked, False)
			except (OSError, ValueError, subprocess.SubprocessError) as error:
				system.say(f"Its Changes was not told that the publish is done: {error}")
