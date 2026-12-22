"""A locked site (1.0.189): Harbor changes nothing of it until it is unlocked; it can still be looked at"""
import ast
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unittest

from flask import Flask, abort, g, jsonify, request
from werkzeug.exceptions import HTTPException

ROOT = Path(__file__).resolve().parents[2]
NAMES = {"site_lock", "env_lock", "env_locks", "read_lock", "task_envs", "write_lock", "lock_handed_over", "refuse_locked", "env_name",
         "refuse_changing_locked_site", "refuse_locked_history", "locked_answer", "changes_who", "route_env", "api_site_lock", "allowed_targets"}
CONSTANTS = {"SITE_NAME_RE", "LOCK_FILE", "ENV_LOCK_RE", "LOCKED_PATHS", "LOCKED_HISTORY"}
ENVIRONMENTS = [{"key": "main", "binding": "shop.dk"}, {"key": "prod", "target": "test", "binding": "test.shop.dk"},
                {"key": "prod", "target": "staging", "binding": "staging.shop.dk", "display_binding": "staging.shop.dk"}]


def lifted(names, constants):
    tree = ast.parse((ROOT / "admin/app.py").read_text())
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            # The routes and hooks are registered on the test's app by hand
            node.decorator_list = []
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in constants for target in node.targets):
            nodes.append(node)
    return ast.Module(body=nodes, type_ignores=[])


class SiteLockTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sites = Path(folder.name)
        (self.sites / "shop.dk").mkdir()
        self.audited = []
        self.admin = True
        self.app = Flask(__name__)
        self.ns = dict(re=re, os=os, json=json, time=time, tempfile=tempfile, abort=abort, jsonify=jsonify, request=request,
                       HARBOR_SITES=str(self.sites), audit=self.audited.append, me=lambda: {"username": "martin"},
                       require_admin=lambda: None, site_arg=lambda data: data["site"] if data["site"] in ("shop.dk", "other.dk", "admin.example.com") else abort(400, "Unknown site"),
                       error=lambda message, status=400: (jsonify(error=message), status),
                       site_info=lambda site, _: {"environments": ENVIRONMENTS}, WEB_ROOT=str(self.sites),
                       is_admin=lambda: self.admin, ADMIN_SITE="admin.example.com", app=self.app,
                       target_ids=lambda root: ["test", "staging"], publishable_targets=lambda site, root: ["test", "staging"],
                       unit_env=lambda site, unit: "test" if unit == "test-shop.dk" else "main",
                       g=g, site_history=type("History", (), {"by": staticmethod(lambda user, who: ":" + who if who else "")}),
                       history_folders=lambda site: {"main": "/x", "test": "/y"},
                       access=type("Access", (), {"can": staticmethod(lambda *args: True)}))
        exec(compile(lifted(NAMES, CONSTANTS), "site lock", "exec"), self.ns)
        self.app.add_url_rule("/api/sites/<name>/lock", view_func=self.ns["api_site_lock"], methods=["POST"])
        self.app.before_request(self.ns["refuse_changing_locked_site"])
        # The routes a locked site's changes come through, each answering OK when let through
        for rule in ("/api/sites/<name>/blocking", "/api/sites/<name>/expiry", "/api/sites/<name>/service", "/api/sites/<name>/config/<kind>", "/api/publish/<name>",
                     "/api/sites/<name>/changes", "/api/sites/<name>/changes/<what>", "/api/history-sites", "/api/history-sites/<what>", "/api/usage/limit"):
            self.app.add_url_rule(rule, endpoint=rule, view_func=lambda **_: jsonify(ok=True), methods=["GET", "POST", "PUT"])
        self.app.errorhandler(HTTPException)(lambda exc: (jsonify(error=exc.description), exc.code))
        self.client = self.app.test_client()

    def lock(self, locked, confirmation="shop.dk", env=None):
        return self.client.post("/api/sites/shop.dk/lock", json={"locked": locked, "confirmation": confirmation, **({"env": env} if env else {})})

    def test_locked_and_unlocked_with_its_name_typed(self):
        self.assertEqual(self.lock(True, "shop").status_code, 400)
        self.assertIsNone(self.ns["site_lock"]("shop.dk"))
        answer = self.lock(True)
        self.assertEqual(answer.json["locked"]["by"], "martin")
        self.assertTrue((self.sites / "shop.dk/locked.json").is_file())
        self.assertEqual(self.lock(False, "").status_code, 400)
        self.assertTrue(self.ns["site_lock"]("shop.dk"))
        self.assertIsNone(self.lock(False).json["locked"])
        self.assertEqual(self.audited, ["Locked shop.dk", "Unlocked shop.dk"])

    def test_a_change_is_refused_and_looking_is_not(self):
        self.lock(True)
        # Not its last day (Expiry…): set on a locked site too, which does nothing of it until it is unlocked (1.6.52)
        self.assertEqual(self.client.post("/api/sites/shop.dk/expiry", json={}).status_code, 200)
        for path in ("/api/sites/shop.dk/blocking", "/api/sites/shop.dk/service", "/api/sites/shop.dk/config/conf", "/api/publish/shop.dk"):
            self.assertEqual(self.client.post(path, json={}).status_code, 423, path)
            self.assertEqual(self.client.get(path).status_code, 200, path)
        # Another site is not
        self.assertEqual(self.client.post("/api/sites/other.dk/service", json={}).status_code, 200)
        # Unlocked, it is changed again
        self.lock(False)
        self.assertEqual(self.client.post("/api/sites/shop.dk/service", json={}).status_code, 200)

    def changes(self, **more):
        """What each way to change a site's history or roll its files back answers"""
        client = self.app.test_client()
        return [client.post(f"/api/sites/shop.dk/changes/{what}", json=more).status_code for what in ("rollback", "accept")] \
            + [client.put("/api/history-sites", json={"site": "shop.dk", "on": False, **more}).status_code] \
            + [client.post(f"/api/history-sites/{what}", json={"site": "shop.dk", **more}).status_code for what in ("clear", "clear-files")]

    def test_its_changes_are_not_rolled_back_or_cleared(self):
        """Settings, Changes did both on a locked site (found 2026-12-16). What is kept can still be seen, and its limits set"""
        client = self.app.test_client()
        self.assertEqual(self.changes(), [200] * 5)
        self.lock(True)
        refused = 423 if self.admin else 200
        self.assertEqual(self.changes(), [refused] * 5)
        self.assertEqual(client.put("/api/history-sites/excludes", json={"site": "shop.dk", "excludes": []}).status_code, refused)
        for path in ("/api/sites/shop.dk/changes", "/api/history-sites", "/api/history-sites/files?site=shop.dk"):
            self.assertEqual(client.get(path).status_code, 200)
        self.assertEqual(client.put("/api/history-sites", json={"site": "other.dk", "on": False}).status_code, 200)
        self.assertEqual(client.put("/api/usage/limit", json={"kind": "site", "name": "shop.dk", "limit_mb": 500}).status_code, 200)
        # A save in Umbraco is still a version of its own, and a name sent by hand is no way around the lock
        self.assertEqual(client.post("/api/sites/shop.dk/changes/saved", json={}).status_code, 200)
        self.assertEqual(client.post("/api/sites/shop.dk/changes/rollback", json={"who": "Anna"}).status_code, refused)

    def test_a_user_in_umbraco_rolls_back_as_before(self):
        """Sent on by the Harbor that manages it, for one who was given Changes: the lock is the administrators'"""
        self.lock(True)
        self.app.before_request_funcs[None].insert(0, lambda: setattr(g, "from_master", True))
        self.assertEqual(self.app.test_client().post("/api/sites/shop.dk/changes/rollback", json={"who": "Anna (Umbraco)"}).status_code, 200)

    def test_tasks_on_a_locked_site_are_refused_also_its_shell_and_service_status(self):
        self.lock(True)
        refuse = self.ns["refuse_locked"]
        with self.app.test_request_context():
            # A multi action leaves it out itself
            for allowed in ({"kind": "bulk", "sites": ["shop.dk"]}, {"kind": "publish_both", "site": "other.dk"}):
                refuse(allowed)
            for refused in ({"kind": "shell", "site": "shop.dk"}, {"kind": "remote_tool", "tool": "check_service", "site": "shop.dk"},
                            {"kind": "unit_tool", "tool": "check_service", "site": "shop.dk"}, {"kind": "script", "script": "check_service.sh", "site": "shop.dk"},
                            {"kind": "publish_both", "site": "shop.dk"}, {"kind": "script", "script": "publish.sh", "site": "shop.dk"},
                            {"kind": "remote_tool", "tool": "edit_service", "site": "shop.dk"}, {"kind": "change_binding", "site": "shop.dk"},
                            {"kind": "prod_action", "site": "shop.dk"}, {"kind": "delete_site", "site": "shop.dk"},
                            {"kind": "dotnet_package", "site": "shop.dk"}, {"kind": "delete_user_made", "sites": ["other.dk", "shop.dk"]},
                            {"kind": "site_export", "site": "shop.dk", "delete": True}):
                with self.assertRaises(HTTPException, msg=refused) as raised:
                    refuse(refused)
                self.assertEqual(raised.exception.code, 423)

    def test_a_locked_site_is_exported_but_not_deleted_with_it(self):
        """A customer moving away is given theirs while it is locked; deleting it waits until it is unlocked (1.0.194)"""
        self.lock(True)
        self.lock(True, "test.shop.dk", "test")
        with self.app.test_request_context():
            self.ns["refuse_locked"]({"kind": "site_export", "site": "shop.dk", "targets": ["main", "test"], "delete": False})
            with self.assertRaises(HTTPException) as raised:
                self.ns["refuse_locked"]({"kind": "site_export", "site": "shop.dk", "targets": ["main", "test"], "delete": True})
            self.assertEqual(raised.exception.code, 423)

    def test_a_lock_file_that_cannot_be_read_still_locks(self):
        (self.sites / "shop.dk/locked.json").write_text("not json")
        self.assertTrue(self.ns["site_lock"]("shop.dk"))
        self.assertIsNone(self.ns["site_lock"]("../shop.dk"))


class AdministratorsLockTests(SiteLockTests):
    """A lock is the administrators': those the site is given to work on it as before"""
    def test_a_user_is_not_stopped_by_it(self):
        self.lock(True)
        self.lock(True, "test.shop.dk", "test")
        self.admin = False
        self.assertEqual(self.client.post("/api/sites/shop.dk/service", json={}).status_code, 200)
        with self.app.test_request_context():
            self.ns["refuse_locked"]({"kind": "publish_both", "site": "shop.dk"})
            self.assertEqual(self.ns["allowed_targets"]("shop.dk", ["test", "staging"], "publish"), ["test", "staging"])
        self.admin = True
        self.assertEqual(self.client.post("/api/sites/shop.dk/service", json={}).status_code, 423)

    def test_a_site_handed_over_is_locked_once(self):
        (self.sites / "made.dk").mkdir()
        self.ns["lock_handed_over"](["made.dk", "nowhere.dk", "admin.example.com", "../etc"], "made by anna")
        self.assertEqual(self.ns["site_lock"]("made.dk")["why"], "made by anna")
        self.assertIsNone(self.ns["site_lock"]("nowhere.dk"))
        # Unlocked by an administrator, it is not locked again until it is handed over again
        self.lock(True)
        self.ns["lock_handed_over"](["shop.dk"], "given to anna")
        self.assertEqual(self.ns["site_lock"]("shop.dk")["by"], "martin", "an existing lock is kept as it is")

    test_locked_and_unlocked_with_its_name_typed = test_a_change_is_refused_and_looking_is_not = None
    test_tasks_on_a_locked_site_are_refused_also_its_shell_and_service_status = test_a_lock_file_that_cannot_be_read_still_locks = None


class EnvironmentLockTests(SiteLockTests):
    """One environment locked alone: its binding typed; only what is done to it refused, and left out of the rest"""
    def test_locked_with_its_binding_typed(self):
        self.assertEqual(self.lock(True, "shop.dk", "test").status_code, 400)
        self.assertEqual(self.lock(True, "test.shop.dk", "nowhere").status_code, 400)
        self.assertEqual(self.lock(True, "test.shop.dk", "test").json["locked"]["by"], "martin")
        self.assertEqual(set(self.ns["env_locks"]("shop.dk")), {"test"})
        self.assertIsNone(self.ns["site_lock"]("shop.dk"))
        self.assertIsNone(self.lock(False, "test.shop.dk", "test").json["locked"])
        self.assertEqual(self.ns["env_locks"]("shop.dk"), {})
        self.assertEqual(self.audited, ["Locked shop.dk · test", "Unlocked shop.dk · test"])

    def test_the_main_site_locked_alone_leaves_its_environments_open(self):
        """It was refused from 1.0.194 to 1.6.24: only the whole site was locked"""
        self.assertEqual(self.lock(True, "shop.dk", "main").json["locked"]["by"], "martin")
        self.assertIsNone(self.ns["site_lock"]("shop.dk"))
        self.assertEqual(set(self.ns["env_locks"]("shop.dk")), {"main"})
        refuse = self.ns["refuse_locked"]
        for refused in ({"kind": "dotnet_package", "site": "shop.dk"}, {"kind": "publish_both", "site": "shop.dk"}, {"kind": "prod_action", "site": "shop.dk", "scope": "test"}):
            with self.assertRaises(HTTPException, msg=refused) as raised:
                refuse(refused)
            self.assertEqual(raised.exception.code, 423)
        for open_still in ({"kind": "prod_action", "site": "shop.dk", "scope": "prod", "target": "test"}, {"kind": "change_binding", "site": "shop.dk", "scope": "prod", "target": "test"}):
            refuse(open_still)
        self.assertIsNone(self.lock(False, "shop.dk", "main").json["locked"])
        self.assertFalse((self.sites / "shop.dk/locked.main.json").exists())

    def test_the_admin_site_is_never_locked(self):
        """Harbor itself, changed by its updates: Lock site is not on its page, and refused (1.0.194); one locked before
        can still be unlocked"""
        (self.sites / "admin.example.com").mkdir()
        lock = lambda locked: self.client.post("/api/sites/admin.example.com/lock", json={"locked": locked, "confirmation": "admin.example.com"})
        answer = lock(True)
        self.assertEqual(answer.status_code, 400)
        self.assertIn("Harbor itself", answer.json["error"])
        self.assertFalse((self.sites / "admin.example.com/locked.json").exists())
        (self.sites / "admin.example.com/locked.json").write_text(json.dumps({"by": "martin", "at": 1}))
        self.assertIsNone(lock(False).json["locked"])
        self.assertFalse((self.sites / "admin.example.com/locked.json").exists())

    def test_only_what_is_done_to_it_is_refused(self):
        self.lock(True, "test.shop.dk", "test")
        refuse = self.ns["refuse_locked"]
        with self.app.test_request_context():
            for allowed in ({"kind": "script", "script": "publish_prod.sh", "site": "shop.dk", "target": "staging"},
                            {"kind": "script", "script": "publish.sh", "site": "shop.dk"}, {"kind": "remote_tool", "tool": "shell", "site": "shop.dk", "target": "staging"},
                            {"kind": "publish_both", "site": "shop.dk"}, {"kind": "change_binding", "site": "shop.dk"}):
                refuse(allowed)
            for refused in ({"kind": "script", "script": "publish_prod.sh", "site": "shop.dk", "target": "test"},
                            {"kind": "prod_action", "site": "shop.dk", "target": "test"}, {"kind": "change_binding", "site": "shop.dk", "scope": "prod", "target": "test"},
                            {"kind": "remote_tool", "tool": "shell", "site": "shop.dk", "target": "test"},
                            {"kind": "sync_env", "site": "shop.dk", "source": "main", "destination": "staging,test"},
                            {"kind": "unit_tool", "tool": "edit_service", "site": "shop.dk", "unit": "test-shop.dk"},
                            {"kind": "delete_site", "site": "shop.dk"}):
                with self.assertRaises(HTTPException, msg=refused) as raised:
                    refuse(refused)
                self.assertEqual(raised.exception.code, 423)
            # Sync settings to all: to those not locked
            task = {"kind": "sync_env", "site": "shop.dk", "source": "main", "destination": "all"}
            refuse(task)
            self.assertEqual(task["destination"], "staging")
            # Publish all and the multi actions leave it out
            self.assertEqual(self.ns["allowed_targets"]("shop.dk", ["test", "staging"], "publish"), ["staging"])

    def test_an_environments_changes_are_its_own_and_the_whole_sites_wait(self):
        self.lock(True, "test.shop.dk", "test")
        self.assertEqual(self.changes(env="test"), [423] * 5)
        self.assertEqual(self.changes(env="main"), [200] * 5)
        # The whole site's at once would be its too (Roll back, Accept and chosen files are the main site's without env)
        self.assertEqual(self.changes(), [200, 200, 423, 423, 200])

    def test_every_environment_locked_publishes_none(self):
        self.lock(True, "test.shop.dk", "test")
        self.lock(True, "staging.shop.dk", "staging")
        with self.app.test_request_context(), self.assertRaises(HTTPException):
            self.ns["refuse_locked"]({"kind": "publish_both", "site": "shop.dk", "environments_only": True})

    def test_its_own_routes_refuse_a_change_to_it(self):
        self.lock(True, "test.shop.dk", "test")
        self.assertEqual(self.client.post("/api/sites/shop.dk/service", json={"scope": "prod", "target": "test"}).status_code, 423)
        self.assertEqual(self.client.post("/api/sites/shop.dk/service", json={"unit": "test-shop.dk"}).status_code, 423)
        self.assertEqual(self.client.post("/api/sites/shop.dk/service", json={"scope": "prod", "target": "staging"}).status_code, 200)
        self.assertEqual(self.client.post("/api/sites/shop.dk/config/conf?scope=remote&target=test", json={}).status_code, 423)
        self.assertEqual(self.client.put("/api/sites/shop.dk/blocking?target=test", json={}).status_code, 423)
        self.assertEqual(self.client.put("/api/sites/shop.dk/blocking", json={}).status_code, 200)

    # The site's own tests are run once, by SiteLockTests
    test_locked_and_unlocked_with_its_name_typed = test_a_change_is_refused_and_looking_is_not = None
    test_tasks_on_a_locked_site_are_refused_also_its_shell_and_service_status = test_a_lock_file_that_cannot_be_read_still_locks = None


class NightlyPermissionsTests(unittest.TestCase):
    def test_a_locked_site_still_has_its_permissions_fixed(self):
        sys.path.insert(0, str(ROOT))
        from harbor.sites import permissions_auto
        from harbor.core.system import Result
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "var/lib/harbor/sites/shop.dk").mkdir(parents=True)
        (root / "var/lib/harbor/sites/shop.dk/locked.json").write_text("{}")
        said, checked = [], []
        system = type("System", (), {"path": lambda self, value: root / str(value).lstrip("/"), "say": lambda self, text: said.append(text)})()
        from unittest.mock import patch
        with patch("harbor.server.users.site_folders", return_value=[Path("/var/www/shop.dk")]), \
                patch.object(permissions_auto, "helper", side_effect=lambda system, site, check: checked.append(site) or Result(0, '{"needed": false}', "")):
            permissions_auto.run(system, now=1)
        # A lock keeps administrators from changing a site, not Harbor's own nightly job
        self.assertEqual(checked, ["shop.dk"])


if __name__ == "__main__":
    unittest.main()
