"""Running a script is given by the right it stands for only when it is Harbor's own: any other runs as root as it is
written, so it is Run custom scripts whatever its name. A user who may publish could otherwise send publish_x.sh
with a publish and run it as root"""
import ast
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402

APP = ROOT_DIR / "admin/app.py"
NAMES = ("authorize_task", "HARBOR_SCRIPTS", "HARBOR_TARGET_SCRIPTS", "SCRIPT_RE", "ADMIN_TASKS", "env_of")


class Denied(Exception):
	pass


def lifted(ns):
	nodes = [node for node in ast.parse(APP.read_text()).body
			 if isinstance(node, ast.FunctionDef) and node.name in NAMES or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in NAMES]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "script rights", "exec"), ns)
	return ns


class ScriptRightsTests(unittest.TestCase):
	def setUp(self):
		import os
		import re
		self.state = tempfile.TemporaryDirectory()
		self.addCleanup(self.state.cleanup)
		# A user who may publish shop.dk, and nothing more
		self.user = {"id": "u_aaaaaa", "username": "anna", "role": "user", "web": True,
					 "sites": {"shop.dk": {"envs": ["main"], "actions": ["publish"]}}}

		def abort(code, text=""):
			raise Denied(code)
		self.ns = lifted({"os": os, "re": re, "access": access, "abort": abort, "me": lambda: self.user,
						  "own_scripts_dir": lambda site: os.path.join(self.state.name, site, "scripts")})

	def allowed(self, script):
		try:
			self.ns["authorize_task"]({"kind": "script", "site": "shop.dk", "script": script})
			return True
		except Denied:
			return False

	def test_harbors_own_publish_by_the_right_to_publish(self):
		self.assertTrue(self.allowed("publish.sh"))

	def test_any_other_script_is_run_custom_scripts_whatever_its_name(self):
		self.assertFalse(self.allowed("publish_x.sh"))
		self.assertFalse(self.allowed("clear_logs_all.sh"))

	def test_a_script_a_publish_sent_is_never_harbors_own(self):
		folder = Path(self.state.name, "shop.dk", "scripts")
		folder.mkdir(parents=True)
		(folder / "publish.sh").write_text("id")
		self.assertFalse(self.allowed("publish.sh"))

	def test_a_user_converts_a_site_they_made_and_no_other(self):
		"""susanne.schlager.dk, made by her as an HTML site and then holding a Flask app, had no Convert to Python for
		her: converting was an administrator's alone"""
		def converts(site):
			try:
				self.ns["authorize_task"]({"kind": "convert_kind", "site": site})
				return True
			except Denied:
				return False
		self.user["sites"]["mine.dk"] = {"envs": ["main"], "new_envs": True, "actions": sorted(access.SITE_ACTION_NAMES)}
		self.user["sites"]["given.dk"] = {"envs": ["main"], "new_envs": True, "actions": sorted(access.SITE_ACTION_NAMES)}
		self.user["made"] = {"sites": ["mine.dk"]}
		self.assertTrue(converts("mine.dk"))
		# Given every right, but not made by them: still an administrator's
		self.assertFalse(converts("given.dk"))
		# Made by them, its files taken away since
		self.user["sites"]["mine.dk"]["actions"] = ["publish"]
		self.assertFalse(converts("mine.dk"))
		self.assertFalse(access.made_site({"role": "admin", "made": {"sites": ["mine.dk"]}}, "mine.dk"))


if __name__ == "__main__":
	unittest.main()
