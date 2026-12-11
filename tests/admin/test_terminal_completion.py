import ast
import codecs
import importlib.util
from pathlib import Path
import re
import subprocess
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from tests.admin.app_targets import add_target_helpers


ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin"


class TerminalCompletionTests(unittest.TestCase):
    def setUp(self):
        names = {"terminal_activity_sites", "terminal_scope", "terminal_auto_close", "terminal_output_problem", "TermSession", "describe"}
        nodes = [node for node in ast.parse((APP / "app.py").read_text()).body
                 if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names]
        # keep_harbor_state and linux_users_changed: Harbor keeps its state and the Linux users after a task; not here
        spec = importlib.util.spec_from_file_location("vns_output_problem", ROOT_DIR / "lib/output_problem.py")
        output_problem = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(output_problem)
        self.ns = {"re": re, "codecs": codecs, "_output_problem": output_problem, "BUFFER_MAX": 1024, "REMOTE_STATUS": {}, "keep_harbor_state": lambda: None, "linux_users_changed": lambda: None,
                   "os": SimpleNamespace(read=Mock())}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "terminal completion", "exec"), self.ns)
        add_target_helpers(self.ns)
    def test_open_shells_do_not_mark_sites_as_working(self):
        activity = self.ns["terminal_activity_sites"]
        for payload in (
            {"kind": "shell", "site": "example.test"},
            {"kind": "remote_tool", "tool": "shell", "site": "example.test"},
            {"kind": "shell", "server": True},
        ):
            self.assertEqual(activity(payload), [])
        for kind in ("fix_permissions", "script", "change_binding", "prod_action"):
            self.assertEqual(activity({"kind": kind, "site": "example.test"}), ["example.test"])
        self.assertEqual(activity({"kind": "remote_tool", "tool": "check_service", "site": "example.test"}),
                         ["example.test"])
        self.assertEqual(activity({"kind": "bulk", "sites": ["one.test", "two.test"]}),
                         ["one.test", "two.test"])

    def test_activity_scope_matches_target_environment(self):
        scope = self.ns["terminal_scope"]
        for payload, expected in (
            ({"kind": "script", "script": "publish.sh"}, "main"),
            ({"kind": "script", "script": "publish_local.sh"}, "main"),
            ({"kind": "script", "script": "publish_prod.sh"}, "prod"),
            ({"kind": "remote_tool"}, "prod"),
            ({"kind": "publish_both"}, "all"),
            ({"kind": "bulk", "action": "local"}, "main"),
            ({"kind": "bulk", "action": "prod"}, "prod"),
            ({"kind": "bulk", "action": "both"}, "all"),
            ({"kind": "bulk", "action": "add"}, "main"),
            ({"kind": "unit_tool", "scope": "prod"}, "prod"),
            ({"kind": "shell", "scope": "prod"}, "prod"),
            ({"kind": "delete_site", "scope": "test"}, "main"),
            ({"kind": "delete_site", "scope": "all"}, "all"),
        ):
            with self.subTest(payload=payload):
                self.assertEqual(scope(payload), expected)

    def test_mutations_close_and_diagnostics_remain(self):
        auto_close = self.ns["terminal_auto_close"]
        for kind in ("create_site", "delete_site", "create_prod", "change_binding", "prod_action",
                     "shell", "dotnet_package", "publish_both", "bulk", "sql_action", "convert_kind"):
            self.assertTrue(auto_close({"kind": kind}), kind)
        for script in ("publish.sh", "publish_local.sh", "publish_prod.sh", "sync_prod.sh",
                       "change_env.sh", "clear_logs.sh", "outdated.sh", "custom.sh", "custom_publish.sh"):
            self.assertTrue(auto_close({"kind": "script", "script": script}), script)
        for script in ("check_service.sh", "edit_service.sh", "edit_conf.sh"):
            self.assertFalse(auto_close({"kind": "script", "script": script}), script)
        for kind in ("unit_tool", "remote_tool"):
            self.assertFalse(auto_close({"kind": kind, "tool": "check_service"}))
        self.assertTrue(auto_close({"kind": "remote_tool", "tool": "shell"}))
        # A shell on a server in Servers closes when it is left, as a shell here does
        self.assertTrue(auto_close({"kind": "server_shell", "name": "linux-02"}))
        self.assertFalse(auto_close({"kind": "apache", "tool": "configtest"}))
        self.assertFalse(auto_close({"kind": "unknown"}))

    def test_output_errors_and_warnings(self):
        problem = self.ns["terminal_output_problem"]
        for text in ("error MSB3202", "FAILED at script.sh:42", "fatal: unable to access",
                     "Unhandled exception.", "System.InvalidOperationException: failure", "Traceback (most recent call last):",
                     "warning NU1903:", "[ERROR] failed", "\x1b[31merror\x1b[0m"):
            self.assertTrue(problem(text), text)
        for text in ("Build succeeded.", "0 Warning(s)", "0 Error(s)", "0 Errors",
                     "No errors detected", "No outdated dependencies were detected",
                     "/var/log/apache2/site-error.log", "ErrorLog /var/log/apache2/example.log"):
            self.assertFalse(problem(text), text)

    def test_dotnets_own_notes_are_not_problems(self):
        """Multi install package was marked as failed by these, on every site that worked"""
        problem = self.ns["terminal_output_problem"]
        for text in ("[test.shop.dk] warn : --no-restore|-n flag was used. No compatibility check will be done and the added package reference will be unconditional.",
                     "[test.shop.dk] MSBuild server unavailable: could not connect to the server within the timeout window; the server may have failed to start. Falling back to an in-process build.",
                     "warn : --no-restore|-n flag was used. No compatibility check will be done and the added package reference will be unconditional."):
            self.assertFalse(problem(text), text)
        self.assertTrue(problem("[test.shop.dk] warning NU1903: Package 'X' 1.0.0 has a known high severity vulnerability"))
        self.assertTrue(problem("[test.shop.dk] error NU1101: Unable to find package VNS.Harbor"))

    def test_custom_script_clean_output_allows_auto_close(self):
        self.assertTrue(self.ns["terminal_auto_close"]({"kind": "script", "script": "custom_publish.sh"}))
        output = "Restore complete (0.4s)\nBuild succeeded in 5.1s\nDelete bin\nDelete Umbraco schema files and App_Plugins\n"
        self.assertFalse(self.ns["terminal_output_problem"](output))
        for issue in ("warning: incomplete cleanup", "error: publish failed"):
            self.assertTrue(self.ns["terminal_output_problem"](output + issue))

    def test_sql_tools_installation_auto_closes_only_with_clean_output(self):
        self.assertTrue(self.ns["terminal_auto_close"]({"kind": "install_sql_tools"}))
        output = "Install mssql-tools18\nsqlcmd installed - open a new shell to get it on PATH\n"
        self.assertFalse(self.ns["terminal_output_problem"](output))
        self.assertTrue(self.ns["terminal_output_problem"](output + "Warning: package needs attention\n"))
        self.assertTrue(self.ns["terminal_output_problem"](output + "Error: installation failed\n"))

    def test_outdated_closes_after_declining_upgrade_without_errors(self):
        self.assertTrue(self.ns["terminal_auto_close"]({"kind": "script", "script": "outdated.sh"}))
        output = """Running dotnet outdated...
Discovering projects...
Analyzing dependencies...
Umbraco.Cms 13.13.0 -> 14.3.4
Version color legend:
<red> : Major version update or pre-release version. Possible breaking changes.
<yellow>: Minor version update. Backwards-compatible features added.
<green> : Patch version update. Backwards-compatible bug fixes.
Do you want to upgrade the packages? (y/n): n
No upgrade performed.
Done.
"""
        self.assertFalse(self.ns["terminal_output_problem"](output))
        self.assertTrue(self.ns["terminal_output_problem"](output + "warning NU1903: vulnerable package"))

    def test_issue_certificate_auto_closes_for_test_and_production(self):
        auto_close = self.ns["terminal_auto_close"]
        for scope in ("test", "prod"):
            self.assertTrue(auto_close({"kind": "prod_action", "action": "issue_certificate",
                                        "scope": scope}))
        self.assertTrue(auto_close({"kind": "script", "script": "issue_certificat.sh"}))
        problem = self.ns["terminal_output_problem"]
        self.assertFalse(problem("Cert success.\nCertificate installed in /etc/ssl/certs/example.test_ecc"))
        self.assertTrue(problem("Warning: certificate renewal needs attention"))
        self.assertTrue(problem("Error: certificate issue failed"))

    def test_acme_informational_error_mentions_are_not_failures(self):
        problem = self.ns["terminal_output_problem"]
        output = (
            "[Fri Nov  6 09:51:45 CET 2026] Checking if there is an error in the Apache config file before starting.\r\n"
            "Syntax OK\r\n"
            "[Fri Nov  6 09:51:45 CET 2026] In case an error causes it to not be restored automatically, you can restore it yourself.\r\n"
            "[Fri Nov  6 09:51:49 CET 2026] Cert success.\r\n"
            "[Fri Nov  6 09:51:50 CET 2026] Reload successful\r\n"
            "Certificate installed in /etc/ssl/certs/example.test_ecc\r\n"
        )
        self.assertFalse(problem(output))
        for line in output.splitlines():
            self.assertFalse(problem(line), line)
        for failure in ("[Fri Nov  6 09:51:45 CET 2026] Error in Apache config",
                        "Syntax error on line 10", "Warning: certificate installation incomplete",
                        "Certificate reload failed"):
            self.assertTrue(problem(output + failure), failure)
        self.assertTrue(problem(output.replace(
            "Checking if there is an error in the Apache config file before starting.",
            "Checking if there is an error in the Apache config file before starting. ERROR: invalid config")))

    def test_problem_survives_replay_buffer_truncation_and_split_chunks(self):
        cls = self.ns["TermSession"]
        for output, expected in (
            ([b"\x1b[3", b"1merr", b"or\x1b[0m: failed\n", b"ok\n" * 2048], True),
            ([b"Build succeeded.\n0 War", b"ning(s)\n0 Error(s)\n"], False),
            ([b"Done\nFatal exception"], True),
        ):
            with self.subTest(expected=expected):
                session = cls.__new__(cls)
                session.id, session.title, session.auto_close = "test", "Create site", True
                session.sites = ["example.test"]
                session.scope = "main"
                session.output_tail, session.output_problem = "", False
                session.update_root = None
                session.buffer, session.lock, session.subscribers = bytearray(), threading.Lock(), set()
                session.proc = SimpleNamespace(fd=1, wait=Mock(), exitstatus=0)
                self.ns["os"].read.side_effect = output + [b""]
                session._read()
                self.assertEqual(session.output_problem, expected)
                self.assertLessEqual(len(session.buffer), self.ns["BUFFER_MAX"])
                metadata = self.ns["describe"](session)
                self.assertTrue(metadata["auto_close"])
                self.assertEqual(metadata["output_problem"], expected)
                self.assertEqual(metadata["exit"], 0)
                self.assertEqual(metadata["sites"], ["example.test"])
                self.assertEqual(metadata["scope"], "main")

    def test_outdated_output_updates_shared_flag_after_completion(self):
        record = Mock()
        self.ns["_publish_module"] = SimpleNamespace(record=record)
        for output, exit_code, expected in (
            ([b"No outdated depen", b"dencies were detected\n"], 0, "current"),
            ([b"Example 1.0 -> 2.0\n", b"No upgrade performed.\n"], 0, "available"),
            ([b"error: feed unavailable\n"], 1, "error"),
        ):
            with self.subTest(expected=expected):
                session = self.ns["TermSession"].__new__(self.ns["TermSession"])
                session.output_tail, session.output_problem = "", False
                session.update_root, session.update_fingerprint = "/var/www/example.test", "before-upgrade"
                session.no_outdated = False
                session.buffer, session.lock, session.subscribers = bytearray(), threading.Lock(), set()
                session.proc = SimpleNamespace(fd=1, wait=Mock(), exitstatus=exit_code)
                self.ns["os"].read.side_effect = output + [b""]
                session._read()
                record.assert_called_with("/var/www/example.test", "updates", "before-upgrade", status=expected)

    def test_browser_closes_only_clean_successful_mutations(self):
        source = (APP / "static/app.js").read_text()
        start = source.index("function connectTerminal(t)")
        function = source[start:source.index("\nfunction openTerminal(", start)]
        test = r"""
const assert = require("node:assert/strict");
const location = {protocol: "https:", host: "admin.test"};
class WebSocket { constructor() { this.send = () => {}; } }
const terminals = {};
const activeTerminal = null;
let currentView = "sites";
const refreshed = [];
const run = async fn => fn();
const loadSites = () => {refreshed.push("sites");};
const loadSqlConnections = () => {refreshed.push("sql");};
const updateSiteActivity = () => {};
"""
        test += function + r"""
for (currentView of ["sites", "sql"]) for (const [autoClose, exit, problem, expected] of [
    [true, 0, false, true], [true, 1, false, false],
    [true, 0, true, false], [false, 0, false, false],
    [true, 0, undefined, false]
]) {
    let removed = false;
    const writes = [];
    const t = {id: "test", autoClose, title: {textContent: "Create site"},
        term: {write: value => writes.push(value)}, remove: () => {removed = true;}};
    connectTerminal(t);
    t.ws.onmessage({data: JSON.stringify({x: exit, output_problem: problem})});
    assert.equal(removed, expected);
    assert.equal(t.exited, true);
    assert.equal(writes.some(text => text.includes("Process exited")), !expected);
    assert.equal(refreshed.pop(), currentView);
}
"""
        result = subprocess.run(["node", "-e", test], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_keyboard_closes_any_finished_terminal_only(self):
        source = (APP / "static/app.js").read_text()
        start = source.index("term.attachCustomKeyEventHandler(")
        handler = source[start:source.index("\n\tterm.onData", start)]
        test = """
const assert = require("node:assert/strict");
let callback, closed;
const term = {attachCustomKeyEventHandler: fn => {callback = fn;}};
const closeDock = () => {closed++;};
const t = {};
""" + handler + """
for (const exited of [false, true]) for (const exitCode of [0, 1, -9]) {
    Object.assign(t, {exited, exitCode});
    for (const key of ["Escape", "Enter", "a"]) {
        closed = 0;
        // Enter or Escape closes a finished terminal; while it runs, Escape is the programs' in it (nano, vim)
        const handled = exited && (key === "Enter" || key === "Escape");
        assert.equal(callback({type:"keydown", key}), !handled);
        assert.equal(closed, handled ? 1 : 0);
        callback({type:"keyup", key});
        assert.equal(closed, handled ? 1 : 0);
    }
}
"""
        result = subprocess.run(["node", "-e", test], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
