"""The server picker on Harbor Master: what waits on the master stays the master's while a member is chosen"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "Needs node")
class ServerPickerTests(unittest.TestCase):
    def test_the_masters_own_attention_while_a_member_is_chosen(self):
        """With sql-02 chosen, Harbor Master showed sql-02's badge: /api/attention went to the member chosen"""
        source = APP.read_text()
        master = source[source.index("const MASTER_PATHS = "):source.index("// The SQL connection and engine chosen")]
        paths = source[source.index("const viaPath = "):source.index("const PAGE_AS_LOADED")]
        harness = """
let serverContext = "sql-02", actionServer = "", serverFilesOn = null;
const ACTION_PATHS = [], userServerOf = () => "";
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
check(apiPath("/api/attention"), "/api/attention");
check(apiPath(viaPath("sql-02", "/api/attention")), "/api/via/sql-02/attention");
check(apiPath("/api/server/tools"), "/api/via/sql-02/server/tools");
"""
        result = subprocess.run(["node", "-e", master + paths + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_headers_files_and_terminal_are_the_masters_on_the_sql_page(self):
        """With a SQL connection on a member chosen on the SQL page, the header's Files and Terminal opened that member's:
        they are the master's, or the server chosen in Settings"""
        source = APP.read_text()
        master = source[source.index("const MASTER_PATHS = "):source.index("// The SQL connection and engine chosen")]
        paths = source[source.index("const viaPath = "):source.index("const PAGE_AS_LOADED")]
        harness = """
let serverContext = "test-01", actionServer = "", serverFilesOn = null;
const ACTION_PATHS = [], userServerOf = () => "";
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
// The page's own calls go where it is
check(apiPath("/api/server-fs/list"), "/api/via/test-01/server-fs/list");
// The header's Files open on the master, then on the server chosen in Settings
serverFilesOn = "";
check(apiPath("/api/server-fs/list?path=%2F"), "/api/server-fs/list?path=%2F");
serverFilesOn = "sql-02";
check(apiPath("/api/server-fs/upload"), "/api/via/sql-02/server-fs/upload");
check(apiPath(apiPath("/api/server-fs/list")), "/api/via/sql-02/server-fs/list");
// A terminal's calls go to its own server
check(apiPath("/api/term", { server: "" }), "/api/term");
check(apiPath("/api/term/7/close", { server: "sql-02" }), "/api/via/sql-02/term/7/close");
check(apiPath("/api/via/x/term", { server: "" }), "/api/via/x/term");
"""
        result = subprocess.run(["node", "-e", master + paths + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_what_a_badge_is_about_keeps_whose_it_is(self):
        """On the master's Health and Usage every server is shown: what a badge is about is found in its server's section"""
        source = APP.read_text()
        merge = source[source.index("function withMembers("):source.index("// A badge in Settings' menu clicked")]
        harness = """
const MEMBER_PARTS = ["health", "usage"];
const merged = withMembers({ health: { count: 1, tone: "amber", title: "x", focus: ["health"] }, updates: { count: 1, tone: "amber", title: "y", focus: ["harbor"] } },
	{ "sql-02": { health: { count: 2, tone: "red", title: "z", focus: ["health"] }, jobs: { count: 1, tone: "red", title: "j", focus: ["job:a"] } } });
const check = (got, wanted) => { if (JSON.stringify(got) !== JSON.stringify(wanted)) throw new Error(JSON.stringify(got) + " != " + JSON.stringify(wanted)); };
check(merged.health.focus, ["health@", "health@sql-02"]);
check(merged.health.count, 3);
check(merged.updates.focus, ["harbor"]);
check(merged.jobs, undefined);
// Settings in the top menu: a member's OS updates count too, though they are on its own Updates
const all = withMembersOs(merged, { "linux-02": { updates: { count: 2, os: 1, tone: "amber", title: "Harbor v9 is out\\n4 security updates for the OS" } } });
check(Object.values(all).reduce((sum, item) => sum + item.count, 0), 3 + 1 + 1);
check(all["os-updates@linux-02"].count, 1);
"""
        result = subprocess.run(["node", "-e", merge + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
