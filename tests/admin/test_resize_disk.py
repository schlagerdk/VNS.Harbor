"""Change… on a VM: a bigger disk is in use when Save is done, with no Take in use after it (1.6.9)"""
import ast
import json
from pathlib import Path
import subprocess
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
GROWN = json.dumps({"disks": [{"mount": "/"}], "any": True})
NOTHING = json.dumps({"disks": [], "any": False})


def answer(code=0, out="", err=""):
	return types.SimpleNamespace(returncode=code, stdout=out, stderr=err)


class ResizeDiskTests(unittest.TestCase):
	def setUp(self):
		tree = ast.parse((ROOT / "admin/app.py").read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "take_disks_in_use"]
		self.ran, self.answers = [], []
		self.local = types.SimpleNamespace(run=lambda argv, **_: self.told(argv), SubprocessError=subprocess.SubprocessError)
		self.ns = {"json": json, "subprocess": self.local, "HARBOR_COMMAND": "/opt/harbor", "time": types.SimpleNamespace(sleep=lambda seconds: None),
			"app": types.SimpleNamespace(logger=mock.Mock())}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "resize", "exec"), self.ns)

	def told(self, command):
		self.ran.append(command)
		return self.answers.pop(0)

	def test_here_once_the_server_sees_the_new_size(self):
		self.answers = [answer(out=NOTHING), answer(out=GROWN), answer()]
		self.assertEqual(self.ns["take_disks_in_use"](""), "")
		self.assertEqual(self.ran[-1], ["/usr/bin/python3", "/opt/harbor", "server", "hardware", "--apply"])

	def test_on_a_server_in_servers_over_ssh(self):
		self.answers = [answer(out=GROWN), answer()]
		with mock.patch("harbor.server.servers.server", return_value={"host": "192.0.2.15"}), \
				mock.patch("harbor.server.servers.remote", side_effect=lambda system, entry, command, check: self.told((entry["host"], command))):
			self.assertEqual(self.ns["take_disks_in_use"]("web-03"), "")
		self.assertEqual(self.ran[-1], ("192.0.2.15", "/usr/local/bin/harbor server hardware --apply"))

	def test_why_it_is_not_in_use_is_said(self):
		self.answers = [answer(out=GROWN), answer(1, err="growpart failed")]
		self.assertEqual(self.ns["take_disks_in_use"](""), "growpart failed")
		self.answers = [answer(out=NOTHING)] * 6
		self.assertIn("no new space", self.ns["take_disks_in_use"](""))

	def test_save_starts_no_task_after_it(self):
		source = (ROOT / "admin/static/app.js").read_text()
		start = source.index("async function askResize(")
		self.assertNotIn("openTask(", source[start:source.index("function healthCards(", start)])
