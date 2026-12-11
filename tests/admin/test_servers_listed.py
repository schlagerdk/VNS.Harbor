"""Servers shows every server at once, each asked on its own: one restarting held the page on Asking the servers… (1.0.275)"""
import ast
import os
import re
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parents[2] / "admin/app.py"


class FakeApp:
	def route(self, *args, **kwargs):
		return lambda function: function


def lifted(args, kept, last, asked):
	tree = ast.parse(APP.read_text())
	nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_servers"]
	status = {"at": 0.0, "servers": last, "reading": False}

	def one(given):
		asked.append(given)
		if given == ["--here"]:
			return [{"name": "harbor", "this": True, "reachable": True}]
		return [{"name": given[0], "reachable": True, "harbor": {"name": "1.0.275"}}]

	def servers_status():
		raise AssertionError("every server read at once")

	namespace = {"app": FakeApp(), "require_admin": lambda: None, "jsonify": lambda **data: data, "os": os, "re": re,
				 "HARBOR_COMMAND": __file__, "request": types.SimpleNamespace(args=args), "server_status_one": one,
				 "servers_status": servers_status, "this_release": lambda: "1.0.275", "SERVERS_STATUS": status,
				 "SERVERS_STATUS_LOCK": threading.Lock(), "error": lambda text, code=400: ({"error": text}, code)}
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "servers", "exec"), namespace)
	harbor = types.ModuleType("harbor")
	core, system_module, server, servers = (types.ModuleType(name) for name in ("harbor.core", "harbor.core.system", "harbor.server", "harbor.server.servers"))
	system_module.System = lambda: None
	servers.servers = lambda system: kept
	harbor.core, harbor.server, core.system, server.servers = core, server, system_module, servers
	modules = {"harbor": harbor, "harbor.core": core, "harbor.core.system": system_module, "harbor.server": server, "harbor.server.servers": servers}
	with mock.patch.dict(sys.modules, modules):
		return namespace["api_servers"](), status


class ServersListedTests(unittest.TestCase):
	def test_every_server_is_listed_at_once_and_asked_on_its_own(self):
		kept = {"test-01": {"host": "192.0.2.10", "user": "root", "port": 22, "member": True},
				"prod-01": {"host": "192.0.2.11", "user": "root", "port": 22, "member": True}}
		last = [{"name": "harbor", "this": True}, {"name": "prod-01", "reachable": True, "harbor": {"name": "1.0.274"}}]
		asked = []
		found, _ = lifted({"listed": "1"}, kept, last, asked)
		# Only this server asked: test-01 restarting holds nothing back
		self.assertEqual(asked, [["--here"]])
		names = [(item["name"], item.get("pending", False)) for item in found["servers"]]
		self.assertEqual(names, [("harbor", False), ("prod-01", True), ("test-01", True)])
		# prod-01 as it was last read; test-01, never read, by its entry
		self.assertEqual(found["servers"][1]["harbor"], {"name": "1.0.274"})
		self.assertTrue(found["servers"][2]["unread"])
		self.assertEqual(found["servers"][2]["host"], "192.0.2.10")

	def test_one_server_asked_is_kept_for_the_badge(self):
		last = [{"name": "harbor", "this": True}, {"name": "prod-01", "harbor": {"name": "1.0.274"}}]
		asked = []
		found, status = lifted({"name": "prod-01"}, {}, last, asked)
		self.assertEqual(asked, [["prod-01"]])
		self.assertEqual(found["server"]["harbor"], {"name": "1.0.275"})
		self.assertEqual(status["servers"][1]["harbor"], {"name": "1.0.275"})
		self.assertEqual(lifted({"name": "../x"}, {}, last, [])[0][1], 400)


if __name__ == "__main__":
	unittest.main()
