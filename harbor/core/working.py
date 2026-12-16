"""lib/working.py, what Harbor is working on now, for harbor's own commands (keep-alive reads the same marks)"""
import sys

from harbor.core.paths import PACKAGE_ROOT


def marks():
	"""From this release's own lib, never /opt/harbor/current's: every command asks, also the self use of a new release,
	when current is still the one before"""
	lib = str(PACKAGE_ROOT / "lib")
	if lib not in sys.path:
		sys.path.insert(0, lib)
	import working as module
	return module
