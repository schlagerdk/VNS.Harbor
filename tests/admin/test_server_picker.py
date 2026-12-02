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
let serverContext = "sql-02", actionServer = "";
const ACTION_PATHS = [], userServerOf = () => "";
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
check(apiPath("/api/attention"), "/api/attention");
check(apiPath(viaPath("sql-02", "/api/attention")), "/api/via/sql-02/attention");
check(apiPath("/api/server/tools"), "/api/via/sql-02/server/tools");
"""
        result = subprocess.run(["node", "-e", master + paths + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
