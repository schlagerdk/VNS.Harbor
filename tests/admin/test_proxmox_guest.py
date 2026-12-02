"""Proxmox… on a server's card: its VM or container found by its address, also for a server added by its name"""
import ast
from pathlib import Path
import re
import sys
import types
import unittest
from unittest import mock

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"


class ProxmoxGuestTests(unittest.TestCase):
	def setUp(self):
		self.asked = []
		# The real module, its calls to Proxmox replaced: the route imports it from its package, as other tests may have
		sys.path.insert(0, str(ROOT_DIR))
		from harbor.server import proxmox
		for name, value in (("load", lambda: {"host": "pve.example.com"}),
				("find_guest", lambda settings, host: self.asked.append(host) or {"vmid": 101, "node": "pve01", "kind": "qemu", "address": host}),
				("health", lambda settings, guest: {"guest": guest}), ("nodes", lambda settings: ["pve01", "pve02"]), ("node_loads", lambda settings: {})):
			patcher = mock.patch.object(proxmox, name, value)
			patcher.start()
			self.addCleanup(patcher.stop)
		self.app = Flask(__name__)
		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name == "api_proxmox_guest"]
		resolver = types.SimpleNamespace(gethostbyname=lambda name: {"sql-02": "192.0.2.21"}.get(name) or (_ for _ in ()).throw(OSError("unknown")))
		self.ns = {"app": self.app, "re": re, "socket": resolver, "request": request, "jsonify": jsonify, "require_admin": lambda: None,
				   "error": lambda text, code=400: (jsonify(error=text), code)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "proxmox guest", "exec"), self.ns)

	def guest(self, host):
		with self.app.test_request_context(query_string={"host": host}):
			answer = self.ns["api_proxmox_guest"]()
		return answer if isinstance(answer, tuple) else (answer, 200)

	def test_a_server_by_its_address(self):
		self.assertEqual(self.guest("192.0.2.19")[1], 200)
		self.assertEqual(self.asked, ["192.0.2.19"])

	def test_a_server_added_by_its_name_is_found_by_its_address(self):
		answer, status = self.guest("sql-02")
		self.assertEqual(status, 200, answer.get_json())
		self.assertEqual(self.asked, ["192.0.2.21"])

	def test_a_name_not_found_says_so(self):
		answer, status = self.guest("nowhere")
		self.assertEqual(status, 400)
		self.assertIn("not found by its name", answer.get_json()["error"])
		self.assertEqual(self.guest("not a host!")[1], 400)


if __name__ == "__main__":
	unittest.main()
