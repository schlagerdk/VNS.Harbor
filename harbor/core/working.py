"""lib/working.py, what Harbor is working on now, for harbor's own commands (keep-alive reads the same marks)"""
import sys

from harbor.core.paths import LIB


def marks():
	if str(LIB) not in sys.path:
		sys.path.insert(0, str(LIB))
	import working as module
	return module
