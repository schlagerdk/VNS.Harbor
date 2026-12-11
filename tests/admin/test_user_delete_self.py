"""An administrator cannot delete, lock or demote their own user: the server refuses it, and the editor has neither Delete user
nor Locked, nor User as its role, for it"""
import ast
import threading
from pathlib import Path
import unittest

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"
JS = ROOT_DIR / "admin/static/app.js"


class UserDeleteSelfTests(unittest.TestCase):
	def setUp(self):
		self.app = Flask(__name__)
		self.cfg = {"users": [{"id": "u_me", "username": "me", "role": "admin"}, {"id": "u_other", "username": "other", "role": "user"}]}
		self.saved = []
		self.pushed = []
		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in ("api_user", "delete_user", "api_user_two_factor_reset")]
		self.ns = {"app": self.app, "request": request, "jsonify": jsonify, "cfg": self.cfg, "CONFIG_LOCK": threading.Lock(), "require_admin": lambda: None,
				   "users_from_master": lambda: None, "me": lambda: {"id": "u_me"}, "save_config": lambda: self.saved.append(True),
				   "linux_users_changed": lambda: None, "audit": lambda text: None, "push_master_users": lambda: self.pushed.append(self.ns["CONFIG_LOCK"].locked()), "pushed_said": lambda result: "",
				   "factors_changed": lambda user_id: None, "error": lambda text, code=400: (jsonify(error=text), code)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "api_user", "exec"), self.ns)

	def delete(self, user_id):
		with self.app.test_request_context(method="DELETE"):
			answer = self.ns["api_user"](user_id)
			return answer if isinstance(answer, tuple) else (answer, 200)

	def test_their_own_user_is_not_deleted(self):
		_answer, code = self.delete("u_me")
		self.assertEqual(code, 400)
		self.assertEqual([user["id"] for user in self.cfg["users"]], ["u_me", "u_other"])
		self.assertEqual(self.saved, [])

	def test_another_user_is_deleted(self):
		_answer, code = self.delete("u_other")
		self.assertEqual(code, 200)
		self.assertEqual([user["id"] for user in self.cfg["users"]], ["u_me"])
		# The members told once the lock is let go: told with it held, the master hung for good (1.0.283)
		self.assertEqual(self.pushed, [False])

	def test_their_own_user_is_not_locked(self):
		with self.app.test_request_context(method="PUT", json={"disabled": True}):
			_answer, code = self.ns["api_user"]("u_me")
		self.assertEqual(code, 400)
		self.assertFalse(self.cfg["users"][0].get("disabled"))
		self.assertEqual(self.saved, [])

	def test_their_own_two_step_is_not_reset_here(self):
		self.cfg["users"][0]["two_factor"] = {"totp": {"secret": "x"}}
		with self.app.test_request_context(method="DELETE"):
			answer = self.ns["api_user_two_factor_reset"]("u_me")
		self.assertEqual(answer[1], 400)
		self.assertEqual(self.cfg["users"][0]["two_factor"], {"totp": {"secret": "x"}})

	def test_users_lists_everyone_but_themselves(self):
		self.assertIn("const users = usersData.users.filter((user) => user.id !== currentUser.id);", JS.read_text())

	def test_the_editor_has_no_delete_nor_locked_for_their_own_user(self):
		script = JS.read_text()
		self.assertIn('$("#user-danger").hidden = asTemplate ? !editTemplate.id : !editing || user.id === currentUser.id;', script)
		self.assertIn('userForm.disabled.closest(".sync-option").hidden = editing && user.id === currentUser.id;', script)
		self.assertIn('userRole.disabled = editing && user.id === currentUser.id;', script)

	def test_their_own_user_is_not_made_a_user(self):
		with self.app.test_request_context(method="PUT", json={"role": "user"}):
			_answer, code = self.ns["api_user"]("u_me")
		self.assertEqual(code, 400)
		self.assertEqual(self.cfg["users"][0]["role"], "admin")


if __name__ == "__main__":
	unittest.main()
