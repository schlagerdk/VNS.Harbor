"""CONFIG_LOCK is a plain lock: what takes it again while it is held hangs that request for good (1.0.283)"""
import ast
from pathlib import Path
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/app.py"


class ConfigLockTests(unittest.TestCase):
	def test_nothing_that_takes_the_lock_is_called_while_it_is_held(self):
		"""Delete user told the members with the lock held: server_tones took it again, and harbor hung, the user's
		window open and the page forgetting it was a master"""
		tree = ast.parse(APP.read_text())
		functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

		def holds_lock(node):
			return isinstance(node, ast.With) and any(isinstance(item.context_expr, ast.Name) and item.context_expr.id == "CONFIG_LOCK" for item in node.items)

		def called(node):
			return {call.func.id for call in ast.walk(node) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)}

		# Every function that takes the lock, and every one that calls such a function (as far as app.py's own go)
		takes = {name for name, node in functions.items() if any(holds_lock(inner) for inner in ast.walk(node))}
		changed = True
		while changed:
			found = {name for name, node in functions.items() if name not in takes and called(node) & takes}
			changed = bool(found)
			takes |= found
		problems = []
		for name, node in functions.items():
			for block in (inner for inner in ast.walk(node) if holds_lock(inner)):
				again = set().union(*(called(statement) for statement in block.body)) & takes
				if again:
					problems.append(f"{name} calls {', '.join(sorted(again))} with CONFIG_LOCK held")
		self.assertEqual(problems, [])


if __name__ == "__main__":
	unittest.main()
