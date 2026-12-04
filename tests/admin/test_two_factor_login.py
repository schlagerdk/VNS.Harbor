"""Signing in with two-step sign-in (1.0.149): the password, then the app's code, a mailed code or a recovery code; set
up at sign-in when it is required; and a user's secrets never shown or lost when an administrator edits them"""
import ast
import importlib.util
from pathlib import Path
import secrets
import threading
import time
from types import SimpleNamespace
import re
import unittest
import urllib.parse

from flask import Flask, jsonify, request, session

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


two_factor = load("two_factor_login_test", ROOT_DIR / "lib/two_factor.py")
access = load("access_login_test", ROOT_DIR / "lib/access.py")
FUNCTIONS = {"login", "factors_of", "passkeys_ready", "start_session", "pending_user", "masked_mail", "mail_code", "mail_pending_code",
             "finish_second", "add_method", "show_recovery", "factors_changed", "login_second", "login_setup", "login_recovery", "csrf_token",
             "two_factor_state", "passkey_site", "named_passkeys", "api_two_factor_totp", "remove_method", "password_refused",
             "two_factor_required", "login_passkey_options", "json_answer"}
CONSTANTS = {"PENDING_MINUTES", "MAIL_EVERY", "MAIL_TIMES"}
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


def hashed(password):
	return "hash:" + password


class TwoFactorLoginTests(unittest.TestCase):
	def setUp(self):
		app = Flask(__name__)
		app.secret_key = "test"
		self.cfg = {"user": "root", "password_hash": hashed("root-password"), "users": [
			{"id": "u_aaaaaa", "username": "anna", "email": "anna@example.com", "role": "user", "version": 1, "password_hash": hashed("anna-password"),
			 "two_factor": {"totp": {"secret": SECRET, "added": 1}}},
			{"id": "u_bbbbbb", "username": "bo", "role": "user", "version": 1, "password_hash": hashed("bo-password")}]}
		self.mailed = []
		self.audits = []
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS]
		nodes += [node for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in CONSTANTS for target in node.targets)]
		self.ns = dict(
			app=app, request=request, session=session, re=re, urllib=urllib, jsonify=jsonify, secrets=secrets, threading=threading,
			time=SimpleNamespace(time=time.time, sleep=lambda seconds: None), cfg=self.cfg, access=access, _two_factor=two_factor,
			TWO_FACTOR_PENDING=two_factor.Pending(), CONFIG_LOCK=threading.Lock(), FAIL_LOCK=threading.Lock(), FAILS={},
			check_password_hash=lambda stored, given: stored == hashed(given), client_ip=lambda: "192.0.2.1", login_locked=lambda ip: False,
			record_failure=lambda ip, username="": None, note_login=lambda user_id: None, save_config=lambda: None, audit=self.audits.append,
			has_members=lambda: False, push_master_users=lambda: None, can_mail=lambda: True, ADMIN_SITE="admin.example.com",
			came_from_moved=lambda: "", sign_in_page=lambda: {"forgot": False}, me=lambda: access.find(self.cfg, session.get("uid")),
			error=lambda message, status=400: (jsonify(error=message), status),
			session_user=lambda: access.find(self.cfg, session.get("uid")) if session.get("uid") else None,
			redirect=lambda path: (f"redirect {path}", 302),
			render_template=lambda name, **values: f"{values.get('mode', 'login')}|{values.get('way', '')}|{values.get('error', '')}|{values.get('said', '')}|{' '.join(values.get('codes') or [])}|{values.get('step', '')}",
			_keep_alive_module=SimpleNamespace(report=SimpleNamespace(load_mail=lambda: {}, code_mail_html=lambda *args: "<html>",
				send=lambda settings, to, subject, body, html=None: self.mailed.append((to, subject, body)))))
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "two-step sign-in", "exec"), self.ns)
		app.add_url_rule("/", "index", lambda: f"in as {session.get('uid')}")
		self.client = app.test_client()

	def sign_in(self, username, password):
		return self.client.post("/login", data={"username": username, "password": password}).get_data(as_text=True)

	def code(self, step_offset=0):
		return two_factor.code_at(SECRET, int(time.time() // 30) + step_offset)

	def test_without_two_step_the_password_signs_in(self):
		self.assertEqual(self.sign_in("bo", "bo-password"), "redirect /")
		with self.client.session_transaction() as stored:
			self.assertEqual(stored["uid"], "u_bbbbbb")

	def test_the_password_alone_is_not_in_with_an_app(self):
		self.assertEqual(self.sign_in("anna", "anna-password"), "redirect /login/second")
		with self.client.session_transaction() as stored:
			self.assertNotIn("uid", stored, "not signed in before the second step")
		self.assertTrue(self.client.get("/login/second").get_data(as_text=True).startswith("second|totp|"))
		wrong = self.client.post("/login/second", data={"method": "totp", "code": "000000" if self.code() != "000000" else "111111"}).get_data(as_text=True)
		self.assertIn("That code is not right", wrong)
		self.assertEqual(self.client.post("/login/second", data={"method": "totp", "code": self.code()}).get_data(as_text=True), "redirect /")
		with self.client.session_transaction() as stored:
			self.assertEqual(stored["uid"], "u_aaaaaa")
			self.assertNotIn("pending", stored)

	def test_a_way_not_set_up_is_not_taken(self):
		self.sign_in("anna", "anna-password")
		# Anna has no email codes: a code by mail is neither sent nor taken
		self.client.post("/login/second", data={"method": "totp", "send": "email"})
		self.assertEqual(self.mailed, [])
		self.assertIn("not right", self.client.post("/login/second", data={"method": "email", "code": "123456"}).get_data(as_text=True))

	def test_a_mailed_code(self):
		"""The code is mailed as the step is shown: it had to be asked for with a button first (1.0.149)"""
		self.cfg["users"][0]["two_factor"]["email"] = {"on": True}
		self.sign_in("anna", "anna-password")
		said = self.client.get("/login/second?method=email").get_data(as_text=True)
		self.assertIn("A code is on its way to a***@example.com", said)
		(to, subject, body), = self.mailed
		self.assertEqual(to, ["anna@example.com"])
		code = subject.split()[0]
		self.assertIn(code, body)
		# Shown again (a reload): not mailed again; asked for at once: not either
		self.client.get("/login/second?method=email")
		self.assertIn("Wait 30 seconds", self.client.post("/login/second", data={"method": "email", "send": "email"}).get_data(as_text=True))
		self.assertEqual(len(self.mailed), 1)
		self.assertEqual(self.client.post("/login/second", data={"method": "email", "code": code}).get_data(as_text=True), "redirect /")

	def test_a_recovery_code_once(self):
		codes, hashes = two_factor.new_recovery_codes()
		self.cfg["users"][0]["two_factor"]["recovery"] = {"hashes": hashes}
		self.sign_in("anna", "anna-password")
		self.assertEqual(self.client.post("/login/second", data={"method": "recovery", "code": codes[0]}).get_data(as_text=True), "redirect /")
		self.assertIn("anna signed in with a recovery code (9 left)", self.audits)
		self.sign_in("anna", "anna-password")
		self.assertIn("not right", self.client.post("/login/second", data={"method": "recovery", "code": codes[0]}).get_data(as_text=True))

	def test_a_used_app_code_is_not_taken_again(self):
		self.sign_in("anna", "anna-password")
		code = self.code()
		self.client.post("/login/second", data={"method": "totp", "code": code})
		self.client.post("/logout")
		self.sign_in("anna", "anna-password")
		self.assertIn("not right", self.client.post("/login/second", data={"method": "totp", "code": code}).get_data(as_text=True))

	def test_a_code_sent_twice_signs_in_both_times(self):
		"""The app's code sent twice at once (a password manager sends the form, and Enter too): the first signed in, the
		second, with the session from before, said the code was used, and its cookie took the sign-in away (1.0.149)"""
		self.sign_in("anna", "anna-password")
		with self.client.session_transaction() as stored:
			before = dict(stored)
		code = self.code()
		self.assertEqual(self.client.post("/login/second", data={"method": "totp", "code": code}).get_data(as_text=True), "redirect /")
		with self.client.session_transaction() as stored:
			stored.clear()
			stored.update(before)
		self.assertEqual(self.client.post("/login/second", data={"method": "totp", "code": code}).get_data(as_text=True), "redirect /")
		with self.client.session_transaction() as stored:
			self.assertEqual(stored["uid"], "u_aaaaaa")
		# Another sign-in (a new password, its own second step) may not use that code
		self.sign_in("anna", "anna-password")
		self.assertIn("not right", self.client.post("/login/second", data={"method": "totp", "code": code}).get_data(as_text=True))

	def test_the_second_step_needs_the_password_first(self):
		self.assertEqual(self.client.get("/login/second").get_data(as_text=True), "redirect /login")
		self.assertEqual(self.client.post("/login/second", data={"method": "totp", "code": self.code()}).get_data(as_text=True), "redirect /login")
		with self.client.session_transaction() as stored:
			self.assertNotIn("uid", stored)

	def test_a_second_step_that_ran_out(self):
		self.sign_in("anna", "anna-password")
		with self.client.session_transaction() as stored:
			stored["pending"] = {**stored["pending"], "at": time.time() - 11 * 60}
		self.assertEqual(self.client.post("/login/second", data={"method": "totp", "code": self.code()}).get_data(as_text=True), "redirect /login")

	def test_required_of_one_user_is_not_required_of_another(self):
		"""Two-step sign-in is chosen on each user: required of one, the others sign in with their password alone"""
		self.cfg["users"][1]["require_two_factor"] = True
		self.assertEqual(self.sign_in("bo", "bo-password"), "redirect /login/setup")
		self.client.get("/logout")
		with self.client.session_transaction() as stored:
			stored.clear()
		self.cfg["users"][1]["require_two_factor"] = False
		self.assertEqual(self.sign_in("bo", "bo-password"), "redirect /")
		# Always of an administrator, also one saved before it was
		self.cfg["users"][1]["role"] = "admin"
		self.assertTrue(self.ns["two_factor_required"](self.cfg["users"][1]))
		# Root's is its own choice: never required of it
		self.assertFalse(self.ns["two_factor_required"]({"id": "root", "require_two_factor": True}))

	def test_required_is_set_up_at_sign_in_then_the_codes_shown_once(self):
		self.cfg["users"][1]["require_two_factor"] = True
		self.assertEqual(self.sign_in("bo", "bo-password"), "redirect /login/setup")
		with self.client.session_transaction() as stored:
			self.assertNotIn("uid", stored)
		started = self.client.post("/login/setup", data={"method": "totp"}).get_data(as_text=True)
		self.assertTrue(started.startswith("setup|totp||"))
		secret = self.ns["TWO_FACTOR_PENDING"].items[next(key for key in self.ns["TWO_FACTOR_PENDING"].items if key.startswith("totp:"))]["data"]
		code = two_factor.code_at(secret, int(time.time() // 30))
		self.assertEqual(self.client.post("/login/setup", data={"method": "totp", "code": code}).get_data(as_text=True), "redirect /login/recovery")
		factors = self.cfg["users"][1]["two_factor"]
		self.assertEqual(factors["totp"]["secret"], secret)
		self.assertEqual(len(factors["recovery"]["hashes"]), 10)
		shown = self.client.get("/login/recovery").get_data(as_text=True)
		self.assertTrue(shown.startswith("recovery|"))
		self.assertEqual(len(shown.split("|")[4].split()), 10)
		self.assertEqual(self.client.get("/login/recovery").get_data(as_text=True), "redirect /", "shown once")


	def test_profile_says_email_codes_are_off_until_turned_on(self):
		"""Email codes showed On for everyone with an email: its address was sent in the same field (1.0.149)"""
		with self.ns["app"].test_request_context("/api/profile/two-factor", base_url="https://admin.example.com"):
			state = self.ns["two_factor_state"](self.cfg["users"][0])
		self.assertIs(state["email"], False)
		self.assertEqual(state["email_address"], "anna@example.com")
		self.assertTrue(state["on"] and state["totp"])


	def test_the_name_first_then_its_password(self):
		"""Sign in a step at a time (1.0.149): the name, then the password, for a name known or not alike"""
		self.assertEqual(self.client.post("/login", data={"username": "bo"}).get_data(as_text=True), "redirect /login")
		self.assertTrue(self.client.get("/login").get_data(as_text=True).endswith("|password"))
		self.assertEqual(self.client.post("/login", data={"password": "bo-password"}).get_data(as_text=True), "redirect /")
		# A name not known is asked for its password as any other: the page does not tell it is not known
		self.client.post("/login", data={"username": "nobody"})
		self.assertTrue(self.client.get("/login").get_data(as_text=True).endswith("|password"))
		self.assertIn("Wrong password", self.client.post("/login", data={"password": "x"}).get_data(as_text=True))
		# Not you: back to the name
		self.client.get("/login?change=1")
		self.assertTrue(self.client.get("/login").get_data(as_text=True).endswith("|"))

	def test_an_account_with_a_passkey_is_asked_for_it(self):
		self.ns["passkeys_ready"] = lambda: True
		self.cfg["users"][0]["two_factor"]["passkeys"] = [{"id": "abc", "rp_id": "admin.example.com", "public_key": "x"}]
		self.client.post("/login", data={"username": "anna"}, base_url="https://admin.example.com")
		self.assertTrue(self.client.get("/login", base_url="https://admin.example.com").get_data(as_text=True).endswith("|passkey"))
		self.assertTrue(self.client.get("/login?step=password", base_url="https://admin.example.com").get_data(as_text=True).endswith("|password"))
		# A passkey made on another address is none here: the password
		self.cfg["users"][0]["two_factor"]["passkeys"][0]["rp_id"] = "other.example.com"
		self.assertTrue(self.client.get("/login", base_url="https://admin.example.com").get_data(as_text=True).endswith("|password"))
		# The password, then its second step as before
		self.assertEqual(self.client.post("/login", data={"password": "anna-password"}, base_url="https://admin.example.com").get_data(as_text=True), "redirect /login/second")

	def test_continue_asks_for_the_typed_names_passkey(self):
		"""Continue opens the passkey at once (1.0.187): the name typed gets its account's passkeys, and an account
		without one answers as a name not known does, so the page goes on to the next step"""
		self.ns["passkeys_ready"] = lambda: True
		self.cfg["users"][0]["two_factor"]["passkeys"] = [{"id": "YWJj", "rp_id": "admin.example.com", "public_key": "x"}]
		# The webauthn package's options (not installed on every machine the tests run on): the passkeys allowed
		self.ns["_two_factor"] = SimpleNamespace(authentication_options=lambda rp_id, challenge, allowed: __import__("json").dumps(
			{"allowCredentials": [{"id": item["id"]} for item in allowed or []]}))
		ask = lambda name: self.client.post("/login/passkey/options", json={"for": "named", "username": name}, base_url="https://admin.example.com")
		answer = ask(" anna ")
		self.assertEqual(answer.status_code, 200)
		self.assertEqual([item["id"] for item in answer.get_json()["allowCredentials"]], ["YWJj"])
		self.assertEqual(ask("bo").get_json(), {"none": True})
		self.assertEqual(ask("nobody").get_json(), {"none": True})
		# Without a name typed, the name given on the first page as before: one without a passkey refused
		with self.client.session_transaction(base_url="https://admin.example.com") as stored:
			stored["sign_in_name"] = "bo"
		self.assertEqual(self.client.post("/login/passkey/options", json={"for": "named"}, base_url="https://admin.example.com").status_code, 400)


	def test_the_app_set_up_then_signed_in_with_at_once(self):
		"""Set up under Profile, then signed out and in within the same 30 seconds: the app showed the code the set-up
		took, it was refused as used, and five tries locked the address out (1.0.149)"""
		bo = self.cfg["users"][1]
		self.sign_in("bo", "bo-password")
		self.ns["TWO_FACTOR_PENDING"].new_challenge("profile-totp:" + bo["id"], SECRET)
		self.assertEqual(self.client.post("/api/profile/two-factor/totp", json={"code": self.code()}).status_code, 200)
		self.client.get("/logout")
		with self.client.session_transaction() as stored:
			stored.clear()
		self.assertEqual(self.sign_in("bo", "bo-password"), "redirect /login/second")
		self.assertEqual(self.client.post("/login/second", data={"method": "totp", "code": self.code()}).get_data(as_text=True), "redirect /")

	def test_the_second_steps_page_without_one_leaves_a_sign_in_alone(self):
		"""Opened without a second step to go (another tab, the back button): to the sign-in page, and one signed in
		stays signed in"""
		self.sign_in("bo", "bo-password")
		self.assertEqual(self.client.get("/login/second").get_data(as_text=True), "redirect /")
		with self.client.session_transaction() as stored:
			self.assertEqual(stored["uid"], "u_bbbbbb")


class UserModelTests(unittest.TestCase):
	def test_an_administrators_edit_keeps_the_secrets_and_a_page_sees_none(self):
		existing = {"id": "u_aaaaaa", "username": "anna", "role": "user", "password_hash": "x", "two_factor": {"totp": {"secret": SECRET}}}
		edited = access.clean({"username": "anna", "role": "user", "two_factor": {"totp": {"secret": "AAAA"}}}, existing)
		self.assertEqual(edited["two_factor"], {"totp": {"secret": SECRET}}, "kept, and never set by what the admin sends")
		shown = access.public(edited)
		self.assertIs(shown["two_factor"], True)
		self.assertNotIn(SECRET, str(shown))


if __name__ == "__main__":
	unittest.main()
