"""A server in Servers' own files, from the header's Files (harbor/server/server_files.py, lib/remote_files.py): a Linux
server's from / over SSH, a Windows server's share over SMB"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harbor.core.system import RecordingSystem, Stop  # noqa: E402
from harbor.server import server_files  # noqa: E402

spec = importlib.util.spec_from_file_location("remote_files", Path(__file__).resolve().parents[1] / "lib/remote_files.py")
remote_files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(remote_files)


class ServerFilesTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		path = self.root / "var/lib/harbor/servers.json"
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(json.dumps({"iis": {"kind": "windows", "share": "//win/sites", "user": "harbor", "domain": ""},
		                            "web": {"host": "10.0.0.6", "user": "root", "port": "22"},
		                            "db": {"host": "10.0.0.7", "user": "deploy", "port": "2222"}}))

	def files(self, name, answers=None):
		system = RecordingSystem(root=self.root, answers=answers or {})
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			try:
				server_files.files(system, name, json.dumps({"action": "list", "path": ""}))
			except Stop:
				pass
		return system, out.getvalue()

	def test_a_linux_server_from_its_root_over_ssh(self):
		system, out = self.files("web", {"ssh": '{"path": "", "items": []}'})
		line = system.commands[-1]
		self.assertTrue(line.startswith("ssh -p 22 "), line)
		self.assertIn("root@10.0.0.6 env SERVER_ROOT=1 python3 -c", line)
		self.assertEqual(json.loads(system.inputs[-1]), {"action": "list", "path": ""})
		self.assertEqual(json.loads(out), {"path": "", "items": []})
		# Another login than root: as root through sudo, on its own port
		system, _ = self.files("db", {"ssh": "{}"})
		self.assertIn("-p 2222", system.commands[-1])
		self.assertIn("deploy@10.0.0.7 sudo -n env SERVER_ROOT=1", system.commands[-1])

	def test_a_sqlite_file_there_by_its_own_program(self):
		system = RecordingSystem(root=self.root, answers={"ssh": '{"tables": []}'})
		with contextlib.redirect_stdout(io.StringIO()):
			server_files.files(system, "web", json.dumps({"action": "sqlite", "op": "open", "path": "opt/app/data.db"}))
		self.assertIn("SERVER_ROOT=1 python3 -c", system.commands[-1])
		self.assertIn("foreign_key_check", system.commands[-1])
		self.assertEqual(json.loads(system.inputs[-1])["op"], "open")

	def test_a_windows_server_its_share(self):
		system, _ = self.files("iis", {"python3": '{"path": "", "items": [], "windows": true}'})
		self.assertTrue(any("windows_files.py :smb:sites" in line for line in system.commands), system.commands)

	def test_unknown_server_and_no_answer_said_as_errors(self):
		_, out = self.files("nope")
		self.assertIn("No server nope", json.loads(out)["error"])
		from harbor.core.system import Result
		_, out = self.files("web", {"ssh": Result(255, "", "ssh: connect to host 10.0.0.6 port 22: No route to host\n")})
		self.assertEqual(json.loads(out)["error"], "ssh: connect to host 10.0.0.6 port 22: No route to host")


class RemoteFilesServerRootTests(unittest.TestCase):
	def test_a_whole_server_opens_folders_behind_links_and_searches_none(self):
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder).resolve()
			(root / "usr/bin").mkdir(parents=True)
			(root / "usr/bin/tool.sh").write_text("echo\n")
			(root / "empty").mkdir()
			os.symlink("usr/bin", root / "bin")
			listed = {item["name"]: item for item in remote_files.handle(root, {"action": "list", "path": "/"}, server=True)["items"]}
			self.assertTrue(listed["bin"]["dir"])
			# Not searched: from / that would be every file on the server
			self.assertTrue(listed["empty"]["has_editable_files"])
			self.assertEqual(remote_files.handle(root, {"action": "list", "path": "/usr/./bin/"}, server=True)["path"], "usr/bin")
			with self.assertRaisesRegex(ValueError, "root cannot"):
				remote_files.handle(root, {"action": "delete", "path": "/"}, server=True)
			# A site's folder as before: a link is no folder, an empty folder has nothing to edit
			listed = {item["name"]: item for item in remote_files.handle(root, {"action": "list", "path": ""})["items"]}
			self.assertFalse(listed["bin"]["dir"])
			self.assertFalse(listed["empty"]["has_editable_files"])


if __name__ == "__main__":
	unittest.main()
