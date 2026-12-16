"""A server joining a master with users of its own: the master imports them (their login, two-step sign-in but passkeys,
and their access on the member) and they are deleted there, so they sign in on the master; or they are locked or
deleted there. The member gives them only to its master"""
import ast
from pathlib import Path
import re
import sys
import threading
import unittest

from flask import Flask, g, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402
import two_factor  # noqa: E402

APP = ROOT_DIR / "admin/app.py"
MASTER = ("import_own_user", "api_master_own_users", "hosts_nothing", "pushed_said")
MEMBER = ("OWN_USER_ACTIONS", "own_users", "api_membership_own_users")
MEMBER_ANNA = {"id": "u_aaaaaa", "username": "anna", "name": "Anna", "email": "anna@example.com", "role": "user", "password_hash": "hash:anna",
			   "two_factor": {"totp": {"secret": "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "added": 1}}, "access": {"web": True, "sites": {"shop.dk": {"envs": ["main"], "actions": []}}}}
MEMBER_BO = {"id": "u_bbbbbb", "username": "bo", "role": "user", "password_hash": "hash:bo", "access": {"sql": True, "connections": {"c1": {}}}}


def lifted(names, ns):
	nodes = [node for node in ast.parse(APP.read_text()).body
			 if isinstance(node, ast.FunctionDef) and node.name in names or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in names]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "own users", "exec"), ns)
	return ns


class MasterImportTests(unittest.TestCase):
	def setUp(self):
		self.app = Flask(__name__)
		self.cfg = {"user": "root", "users": [{"id": "u_cccccc", "username": "bo", "role": "user", "servers": {"one": {"web": True, "sites": {"a.dk": {}}}}}]}
		self.member_asked = []
		test = self

		class Master:
			@staticmethod
			def ask(system, name, entry, method, path, body=None, **kwargs):
				test.member_asked.append((method, path, body))
				return {"status": 200, "body": {"done": ["anna", "bo"]}}

		self.ns = lifted(MASTER, {"app": self.app, "request": request, "jsonify": jsonify, "re": re, "access": access, "_two_factor": two_factor,
								  "cfg": self.cfg, "CONFIG_LOCK": threading.Lock(), "save_config": lambda: None, "linux_users_changed": lambda: None,
								  "audit": lambda text: None, "require_admin": lambda: None, "me": lambda: {"id": "root"}, "has_members": lambda: True,
								  "web_state": lambda: "off", "site_environments": lambda: {}, "sql_connection_ids": lambda: [],
								  "member_names": lambda: ["two"], "push_master_users": lambda: {}, "OWN_USER_EACH": ("import", "merge", "admin", "lock", "delete", "leave"),
								  "member_own_users": lambda name, member=False: ([dict(MEMBER_ANNA), dict(MEMBER_BO)], None, {}),
								  "error": lambda text, code=400: (jsonify(error=text), code)})
		sys.modules.setdefault("harbor", type(sys)("harbor"))
		self.patch_master(Master)

	def patch_master(self, fake):
		core = type(sys)("harbor.core.system")
		core.Stop = type("Stop", (Exception,), {})
		server = type(sys)("harbor.server")
		server.master = fake
		self.saved = {key: sys.modules.get(key) for key in ("harbor.core", "harbor.core.system", "harbor.server", "harbor.server.master")}
		sys.modules.update({"harbor.core": type(sys)("harbor.core"), "harbor.core.system": core, "harbor.server": server, "harbor.server.master": fake})
		self.addCleanup(self.restore)

	def restore(self):
		for key, value in self.saved.items():
			if value is None:
				sys.modules.pop(key, None)
			else:
				sys.modules[key] = value

	def post(self, action, users=None):
		with self.app.test_request_context(method="POST", json={"member": "two", "action": action, **({"users": users} if users else {})}):
			answer = self.ns["api_master_own_users"]()
			return answer if isinstance(answer, tuple) else (answer, 200)

	def test_imported_here_and_deleted_there(self):
		answer, code = self.post("import")
		self.assertEqual(code, 200, answer.get_json())
		anna = next(user for user in self.cfg["users"] if user["username"] == "anna")
		self.assertEqual(anna["id"], "u_aaaaaa")
		self.assertEqual(anna["password_hash"], "hash:anna", "she signs in here with her own password")
		self.assertEqual(anna["two_factor"]["totp"]["secret"], MEMBER_ANNA["two_factor"]["totp"]["secret"])
		self.assertEqual(anna["servers"]["two"]["sites"], {"shop.dk": {"envs": ["main"], "actions": []}})
		self.assertFalse(anna.get("sites"), "a master hosts nothing of hers itself")
		# One of the same name here is the same person: given the access on the member, keeping their own login
		bo = [user for user in self.cfg["users"] if user["username"] == "bo"]
		self.assertEqual(len(bo), 1)
		self.assertEqual(bo[0]["id"], "u_cccccc")
		self.assertIn("two", bo[0]["servers"])
		self.assertIn("one", bo[0]["servers"])
		self.assertEqual(self.member_asked, [("POST", "/api/membership/own-users", {"action": "delete", "ids": ["u_aaaaaa", "u_bbbbbb"]})])

	def test_locked_there_and_nothing_imported(self):
		self.post("lock")
		self.assertEqual([user["username"] for user in self.cfg["users"]], ["bo"])
		self.assertEqual(self.member_asked[0][2]["action"], "lock")

	def test_each_its_own_choice_the_rest_the_one_for_all(self):
		# bo has a name here and is left there; anna follows the choice for them all
		answer, code = self.post("lock", {"u_bbbbbb": "leave"})
		self.assertEqual(code, 200, answer.get_json())
		self.assertEqual(self.member_asked, [("POST", "/api/membership/own-users", {"action": "lock", "ids": ["u_aaaaaa"]})])
		self.assertNotIn("two", self.cfg["users"][0]["servers"], "a user left there is not merged")

	def test_merged_and_deleted_each_and_a_locked_one_imported_open(self):
		self.ns["member_own_users"] = lambda name, member=False: ([dict(MEMBER_ANNA, disabled=True), dict(MEMBER_BO)], None, {})
		answer, code = self.post("lock", {"u_aaaaaa": "import", "u_bbbbbb": "merge"})
		self.assertEqual(code, 200, answer.get_json())
		anna = next(user for user in self.cfg["users"] if user["username"] == "anna")
		self.assertFalse(anna.get("disabled"), "imported, a user locked there is open here")
		self.assertIn("two", self.cfg["users"][0]["servers"])
		self.assertEqual(self.member_asked, [("POST", "/api/membership/own-users", {"action": "delete", "ids": ["u_aaaaaa", "u_bbbbbb"]})])

	def test_an_administrator_there_and_a_user_here(self):
		# Kept a user: given nothing on the member, where they could do everything
		self.ns["member_own_users"] = lambda name, member=False: ([dict(MEMBER_BO, role="admin")], None, {})
		self.post("import", {"u_bbbbbb": "merge"})
		self.assertEqual(self.cfg["users"][0]["role"], "user")
		self.assertFalse(self.cfg["users"][0]["servers"].get("two"), "an administrator's access there is not a user's")
		# Made an administrator here, as there
		self.post("import", {"u_bbbbbb": "admin"})
		self.assertEqual(self.cfg["users"][0]["role"], "admin")
		self.assertTrue(self.cfg["users"][0]["require_two_factor"])

	def test_a_user_there_and_an_administrator_here(self):
		self.cfg["users"][0]["role"] = "admin"
		answer, _code = self.post("import", {"u_bbbbbb": "merge"})
		self.assertEqual(self.cfg["users"][0]["role"], "admin", "never made a user by it")
		self.assertEqual(self.member_asked[-1][2]["action"], "delete")

	def test_an_administrator_there_is_one_here_only_when_chosen(self):
		# Imported as the rest are, an administrator there is a user here, given nothing there yet
		self.ns["member_own_users"] = lambda name, member=False: ([dict(MEMBER_ANNA, role="admin")], None, {})
		self.post("import")
		anna = next(user for user in self.cfg["users"] if user["username"] == "anna")
		self.assertEqual(anna["role"], "user", "never an administrator of every server by Import for all")
		self.assertFalse(anna["servers"].get("two"))
		self.cfg["users"].remove(anna)
		self.post("import", {"u_aaaaaa": "admin"})
		anna = next(user for user in self.cfg["users"] if user["username"] == "anna")
		self.assertEqual(anna["role"], "admin")
		self.assertTrue(anna["require_two_factor"])

	def test_an_unknown_choice_for_one(self):
		self.assertEqual(self.post("import", {"u_aaaaaa": "keep"})[1], 400)
		self.assertEqual(self.member_asked, [])

	def test_a_master_keeps_what_it_hosts_itself(self):
		# A master that hosts sites and SQL of its own: a user keeps Web Server and SQL Server there
		given = lambda: {"web": True, "create_sites": True, "sftp": True, "sites": {"a.dk": {}}, "sql": True, "manage_connections": True, "connections": {"c1": {}}}
		hosts_nothing = self.ns["hosts_nothing"]
		self.ns.update(web_state=lambda: "on", site_environments=lambda: {"a.dk": ["main"]}, sql_connection_ids=lambda: ["c1"])
		self.assertEqual(hosts_nothing(given()), given())
		# Closed: the sites stay, no new one
		self.ns["web_state"] = lambda: "closed"
		self.assertEqual(hosts_nothing(given()), {**given(), "create_sites": False})
		# Web Server off and no site, no connection: nothing of it here
		self.ns.update(web_state=lambda: "off", site_environments=lambda: {}, sql_connection_ids=lambda: [])
		self.assertEqual(hosts_nothing(given()), {"web": False, "create_sites": False, "umbraco_access": False, "sftp": False, "sites": {}, "sql": False, "manage_connections": False, "connections": {}})

	def test_only_a_member_and_a_known_action(self):
		self.assertEqual(self.post("keep")[1], 400)
		self.assertEqual(self.member_asked, [])


class MemberOwnUsersTests(unittest.TestCase):
	def setUp(self):
		self.app = Flask(__name__)
		self.cfg = {"users": [{"id": "u_aaaaaa", "username": "anna", "role": "user", "password_hash": "h", "web": True, "sites": {"shop.dk": {}},
							   "two_factor": {"totp": {"secret": "S"}, "passkeys": [{"id": "p"}]}},
							  {"id": "u_master", "username": "admin", "role": "admin", "from_master": True}]}
		self.ns = lifted(MEMBER, {"app": self.app, "request": request, "jsonify": jsonify, "g": g, "access": access, "cfg": self.cfg,
								  "CONFIG_LOCK": threading.Lock(), "save_config": lambda: None, "linux_users_changed": lambda: None, "audit": lambda text: None,
								  "me": lambda: {"id": "root", "role": "admin"}, "abort": self.abort,
								  "error": lambda text, code=400: (jsonify(error=text), code)})

	@staticmethod
	def abort(code, text=""):
		raise PermissionError(code)

	def call(self, method="GET", body=None, from_master=True):
		with self.app.test_request_context(method=method, json=body):
			g.from_master = from_master
			answer = self.ns["api_membership_own_users"]()
			return answer if isinstance(answer, tuple) else (answer, 200)

	def test_only_the_master_reads_them(self):
		with self.assertRaises(PermissionError):
			self.call(from_master=False)

	def test_its_own_users_without_passkeys_and_never_the_masters(self):
		users = self.call()[0].get_json()["users"]
		self.assertEqual([user["username"] for user in users], ["anna"])
		self.assertEqual(users[0]["two_factor"], {"totp": {"secret": "S"}}, "a passkey is bound to this address")
		self.assertEqual(users[0]["access"]["sites"], {"shop.dk": {}})

	def test_locked_then_deleted(self):
		self.call("POST", {"action": "lock", "ids": ["u_aaaaaa", "u_master"]})
		self.assertTrue(self.cfg["users"][0]["disabled"])
		self.assertFalse(self.cfg["users"][1].get("disabled"), "a user from the master is not its own")
		self.call("POST", {"action": "delete", "ids": ["u_aaaaaa"]})
		self.assertEqual([user["username"] for user in self.cfg["users"]], ["admin"])


if __name__ == "__main__":
	unittest.main()
