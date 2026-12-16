"""Umbraco access: what each Umbraco user may do with Harbor, chosen in Harbor for each environment
(harbor/umbraco/access.py), and the site's users listed for it"""
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harbor.core.system import RecordingSystem, Stop  # noqa: E402
from harbor.environments import settings  # noqa: E402
from harbor.umbraco import access, backoffice  # noqa: E402

SITE, ANNA, BO = "shop.example.com", "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"


class UmbracoAccessTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.system = RecordingSystem(root=Path(folder.name))

	def rights(self, key=ANNA, env="main"):
		return access.rights(self.system, SITE, env, key)

	def test_nobody_has_anything_until_it_is_given_and_only_on_that_environment(self):
		self.assertEqual(self.rights(), set())
		self.assertFalse(access.chosen(self.system, SITE, "main"))
		access.set_users(self.system, SITE, "main", {ANNA: {"rights": ["sync.settings"], "name": "Anna"}})
		self.assertEqual(self.rights(), {"sync.settings"})
		self.assertEqual(self.rights(BO), set())
		self.assertEqual(self.rights(env="production"), set())
		self.assertFalse(access.chosen(self.system, SITE, "production"))
		for key in ("", "anna@example.com", ANNA.upper() + "x", None):
			self.assertEqual(self.rights(key), set())

	def test_saved_in_place_of_what_it_was(self):
		access.set_users(self.system, SITE, "main", {ANNA: {"rights": ["sync.data"], "ai": "u_1"}})
		self.assertEqual(access.ai_user(self.system, SITE, "main", ANNA), "u_1")
		access.set_users(self.system, SITE, "main", {ANNA: {"rights": []}, BO: {"rights": ["changes.accept"]}})
		self.assertEqual((self.rights(), access.ai_user(self.system, SITE, "main", ANNA)), (set(), ""))
		# Who accepts a change sees it
		self.assertEqual(self.rights(BO), {"changes.see", "changes.accept"})
		# All taken away is still a choice: an older package does not get in again
		access.set_users(self.system, SITE, "main", {})
		self.assertTrue(access.chosen(self.system, SITE, "main"))

	def test_what_is_not_access_is_refused(self):
		for given in (None, [], {"anna": {"rights": []}}, {ANNA: []}, {ANNA: {"rights": "sync.data"}}, {ANNA: {"rights": ["server.root"]}}, {ANNA: {"ai": {"x": 1}}}):
			with self.assertRaises(ValueError, msg=given):
				access.set_users(self.system, SITE, "main", given)
		self.assertFalse(access.chosen(self.system, SITE, "main"))

	def test_only_root_reads_it_and_a_removed_environment_is_forgotten(self):
		access.set_users(self.system, SITE, "staging", {ANNA: {"rights": ["sync.data"]}})
		self.assertEqual(stat.S_IMODE(access.path(self.system, SITE).stat().st_mode), 0o600)
		settings.remove(self.system, f"/var/www/{SITE}", "staging")
		self.assertEqual(self.rights(env="staging"), set())


class UmbracoUsersTests(unittest.TestCase):
	"""The users an environment's Umbraco lists for Harbor"""
	def ask(self, answer):
		asked = []

		class Opener:
			def open(self, request, timeout):
				asked.append(request)
				if isinstance(answer, Exception):
					raise answer
				response = mock.MagicMock()
				response.__enter__.return_value.read.return_value = answer
				return response
		with mock.patch.multiple(backoffice, site_named=lambda system, name: Site(name), runs_package=lambda *args: True,
								 command_keys=lambda *args: {"login_key": "k"}, older_package=lambda *args: "older", address=lambda *args: "https://shop.example.com"):
			return backoffice.umbraco_users(None, SITE, "main", opener=Opener()), asked

	def test_asked_with_a_signed_command_and_only_real_users_are_taken(self):
		users = [{"key": BO, "name": "Bo", "email": "bo@example.com", "active": False, "state": "locked", "lastLogin": None}, {"key": "33333333-2222-3333-4444-555555555555", "name": "Cy", "lastLogin": "<b>"}, {"key": ANNA, "name": "Anna\n", "login": "anna", "lastLogin": "2026-12-16T09:30:00Z", "groups": ["Editors"], "sections": ["content"]}, {"key": "x"}, 7]
		found, asked = self.ask(json.dumps({"users": users}).encode())
		self.assertEqual([(user["name"], user["active"]) for user in found], [("Anna", True), ("Cy", True), ("Bo", False)])
		self.assertEqual([user["login"] for user in found], ["anna", "", ""])
		self.assertEqual([(user["state"], user["last_login"]) for user in found], [("active", "2026-12-16T09:30:00Z"), ("inactive", ""), ("locked", "")], "who never logged in is Inactive, as in Umbraco")
		self.assertEqual((asked[0].get_method(), asked[0].full_url), ("POST", "https://shop.example.com/umbraco/vns-harbor/users"))
		payload = asked[0].get_header("X-harbor-command").split(".")[0]
		import base64
		self.assertEqual(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["action"], "users")

	def test_why_they_cannot_be_listed(self):
		refused = lambda code: urllib.error.HTTPError("", code, "", {}, io.BytesIO(b""))  # noqa: E731
		for answer, says in ((refused(404), "older"), (b"<!doctype html>", "older"), (b"{}", "older"), (refused(401), "refused"), (refused(503), "503"), (OSError("no route"), "no route")):
			with self.assertRaisesRegex(Stop, says):
				self.ask(answer)

	def test_a_project_with_a_newer_package_is_only_to_be_published(self):
		"""It said to update a package the project had already"""
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		system, site = RecordingSystem(root=Path(folder.name)), Site(SITE)
		project = system.path(f"{site.site_root}/Shop.csproj")
		project.parent.mkdir(parents=True)
		project.write_text('<PackageReference Include="VNS.Harbor" Version="18.4.0.10" />')
		with mock.patch.object(backoffice, "read_remote", lambda system, site, environment, name: '"VNS.Harbor/18.4.0.9": {' if name == "Shop.deps.json" else ""):
			said = backoffice.older_package(system, site, "main")
			self.assertIn("runs VNS.Harbor 18.4.0.9, and its project has 18.4.0.10: publish it", said)
			project.write_text('<PackageReference Include="VNS.Harbor" Version="18.4.0.9" />')
			self.assertIn("update it to", backoffice.older_package(system, site, "main"))


class Site:
	def __init__(self, name):
		self.name = name
		self.site_root = f"/var/www/{name}"


if __name__ == "__main__":
	unittest.main()
