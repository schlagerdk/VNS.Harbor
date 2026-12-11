"""Each server's colour, the same on every server's page and kept once given (1.0.266, 1.0.272)"""
import ast
from pathlib import Path
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "admin/app.py"


class ServerTonesTests(unittest.TestCase):
	def load(self, cfg, names, members=True):
		self.saved, self.pushed = 0, 0
		ns = {"cfg": cfg, "CONFIG_LOCK": threading.Lock(), "SERVER_TONE_COUNT": 8, "server_tone_names": lambda: list(names),
			"has_members": lambda: members}

		def save():
			self.saved += 1

		def push():
			self.pushed += 1

		class Thread:
			def __init__(self, target, daemon):
				self.target = target

			def start(self):
				self.target()

		ns.update(save_config=save, push_master_users=push, threading=type("T", (), {"Thread": Thread}))
		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name == "server_tones"]
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		return ns["server_tones"]

	def test_a_member_shows_the_masters_colours(self):
		"""test-01 was blue on its own page (this server's colour there) and another colour on Harbor Master's"""
		cfg = {"server_tones": {"test-01": 0, "prod-01": 4}, "master_server_tones": {"harbor": 0, "prod-01": 4, "test-01": 6}}
		tones = self.load(cfg, ["test-01", "prod-01"], members=False)
		self.assertEqual(tones()["test-01"], 6)
		# Its own are not changed, and nothing is sent from a member
		self.assertEqual(cfg["server_tones"], {"test-01": 0, "prod-01": 4})
		self.assertEqual(self.pushed, 0)

	def test_the_master_keeps_each_colour_and_tells_its_members(self):
		cfg = {}
		tones = self.load(cfg, ["harbor", "kikayo", "prod-01"])
		self.assertEqual(tones(), {"harbor": 0, "kikayo": 1, "prod-01": 2})
		# Sent to the members the first time, and not again while nothing changes
		self.assertEqual(self.pushed, 1)
		tones()
		self.assertEqual(self.pushed, 1)
		# Servers not read for a moment: none loses its colour, so none is given another after
		tones = self.load(cfg, ["harbor"])
		tones()
		self.assertEqual(cfg["server_tones"], {"harbor": 0, "kikayo": 1, "prod-01": 2})
		# A new one: the colour fewest have, the others' as they were, and the members told
		tones = self.load(cfg, ["harbor", "kikayo", "prod-01", "test-01"])
		self.assertEqual(tones()["test-01"], 3)
		self.assertEqual(self.pushed, 1)
		self.assertEqual(cfg["server_tones"]["prod-01"], 2)

	def test_the_colours_go_with_the_users(self):
		source = (ROOT / "harbor/server/master.py").read_text()
		self.assertIn('{"users": listed, **({"server_tones": tones} if tones else {})}', source)
		app = APP.read_text()
		self.assertIn("master.push_users(System(), cfg.get(\"users\", []), tones=server_tones())", app)
		self.assertIn('cfg["master_server_tones"] = kept_tones', app)


if __name__ == "__main__":
	unittest.main()
