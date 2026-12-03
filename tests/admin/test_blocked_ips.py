"""An address that fails to sign in ten times within 15 minutes is blocked, with every name it tried, until an
administrator opens it again; this server itself never is. No longer a limit for everyone together, which anyone
could use to keep every user out"""
import ast
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402

APP = ROOT_DIR / "admin/app.py"
NAMES = ("blocked_ips", "write_blocked", "never_blocked", "login_locked", "record_failure", "api_blocked_ips", "WINDOW", "MAX_FAILS_PER_IP", "MAX_FAILS_GUESSING")


class BlockedTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.path = os.path.join(folder.name, "blocked-ips.json")
		self.app = Flask(__name__)
		self.audits = []
		self.cfg = {"user": "root", "users": [{"id": "u_aaaaaa", "username": "anna", "role": "user"}]}
		nodes = [node for node in ast.parse(APP.read_text()).body
				 if isinstance(node, ast.FunctionDef) and node.name in NAMES or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in NAMES]
		self.ns = {"os": os, "json": json, "time": time, "Path": Path, "app": self.app, "request": request, "jsonify": jsonify, "access": access,
				   "cfg": self.cfg, "FAILS": {}, "FAIL_LOCK": threading.Lock(), "BLOCKED_IPS": self.path, "BLOCKED_CACHE": {"mtime": None, "value": {}},
				   "audit": self.audits.append, "require_admin": lambda: None, "always_allowed": lambda ip: False, "error": lambda text, code=400, field=None: (jsonify(error=text, **({"field": field} if field else {})), code)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "blocked", "exec"), self.ns)

	def fail(self, ip, name, times):
		for _ in range(times):
			self.ns["record_failure"](ip, name)

	def test_the_tenth_failure_blocks_the_address_with_the_names_it_tried(self):
		self.fail("198.51.100.7", "anna", 9)
		self.assertFalse(self.ns["login_locked"]("198.51.100.7"), "nine with one name is not yet")
		self.fail("198.51.100.7", "anne", 1)
		self.assertTrue(self.ns["login_locked"]("198.51.100.7"))
		self.assertFalse(self.ns["login_locked"]("198.51.100.8"), "only that address")
		self.assertEqual(oct(os.stat(self.path).st_mode & 0o777), "0o600")
		with self.app.test_request_context():
			listed = self.ns["api_blocked_ips"]().get_json()["blocked"]
		self.assertEqual(listed[0]["address"], "198.51.100.7")
		self.assertEqual([(name["username"], name["count"], name["known"]) for name in listed[0]["names"]], [("anna", 9, True), ("anne", 1, False)],
						 "the same user again and again, who has a name here")
		self.assertIn("Blocked 198.51.100.7", self.audits[-1])

	def test_the_fifth_failure_blocks_one_guessing_names(self):
		self.fail("198.51.100.9", "anna", 2)
		self.fail("198.51.100.9", "admin", 2)
		self.assertFalse(self.ns["login_locked"]("198.51.100.9"), "four is not yet")
		self.fail("198.51.100.9", "root", 1)
		self.assertTrue(self.ns["login_locked"]("198.51.100.9"), "the fifth, with more than one name tried")

	def test_many_addresses_together_never_keep_everyone_out(self):
		for number in range(100):
			self.fail(f"203.0.113.{number}", "root", 1)
		self.assertFalse(self.ns["login_locked"]("192.0.2.1"))

	def test_this_server_itself_is_never_blocked(self):
		self.fail("127.0.0.1", "anna", 20)
		self.assertFalse(self.ns["login_locked"]("127.0.0.1"))

	def test_opened_again_by_an_administrator(self):
		self.fail("198.51.100.7", "anna", 10)
		with self.app.test_request_context(method="DELETE", json={"address": "198.51.100.7"}):
			self.assertEqual(self.ns["api_blocked_ips"]().get_json()["blocked"], [])
		self.assertFalse(self.ns["login_locked"]("198.51.100.7"))
		self.fail("198.51.100.7", "anna", 9)
		self.assertFalse(self.ns["login_locked"]("198.51.100.7"), "its failures start again from none")


class BlockedByHandTests(BlockedTests):
	def setUp(self):
		super().setUp()
		import re
		self.ns.update(re=re, client_ip=lambda: "192.0.2.50", server_addresses=lambda: ["198.51.100.1"], me=lambda: {"username": "admin"})

	def block(self, address, reason=""):
		with self.app.test_request_context(method="POST", json={"address": address, "reason": reason}):
			answer = self.ns["api_blocked_ips"]()
			return answer if isinstance(answer, tuple) else (answer, 200)

	def test_blocked_by_an_administrator_with_a_reason(self):
		answer, code = self.block(" 203.0.113.9 ", "Scans our sites")
		self.assertEqual(code, 200)
		item = answer.get_json()["blocked"][0]
		self.assertEqual((item["address"], item["by"], item["reason"]), ("203.0.113.9", "admin", "Scans our sites"))
		self.assertTrue(self.ns["login_locked"]("203.0.113.9"))

	def test_never_their_own_address_this_server_or_what_is_no_address(self):
		for address in ("192.0.2.50", "198.51.100.1", "127.0.0.1", "not an address"):
			answer, code = self.block(address)
			self.assertEqual(code, 400, address)
			self.assertEqual(answer.get_json()["field"], "address")
		self.assertFalse(os.path.exists(self.path))


if __name__ == "__main__":
	unittest.main()
