"""xterm.js missing from the page: a task was started on its server and then had no window ("Can't find variable:
Terminal") (1.6.52)"""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "admin/static/app.js").read_text()


@unittest.skipUnless(shutil.which("node"), "needs node")
class TerminalLibraryTests(unittest.TestCase):
	def run_ready(self, loads):
		start = SOURCE.index("let terminalLibrary = null;")
		code = SOURCE[start:SOURCE.index("function openTerminal(", start)]
		script = """
const assert = require("assert");
const loads = %s, asked = [];
const document = { head: { append(node) { asked.push(node.src.split("?")[0]); const ok = loads.shift(); if (ok) globalThis[ok] = {}; setTimeout(ok ? node.onload : node.onerror); } } };
const el = (tag, props) => ({ ...props });
""" % loads + code + """
(async () => {
	let failed = null;
	await terminalLibraryReady().catch((error) => { failed = error.message; });
	console.log(JSON.stringify({ asked, failed }));
})();
"""
		result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return json.loads(result.stdout)

	def test_it_is_fetched_again_when_the_page_did_not_get_it(self):
		self.assertEqual(self.run_ready('["Terminal", "FitAddon"]'), {"asked": ["/static/vendor/xterm.js", "/static/vendor/xterm-addon-fit.js"], "failed": None})

	def test_nothing_is_started_when_it_cannot_be_had(self):
		found = self.run_ready("[null]")
		self.assertIn("Nothing was started", found["failed"])
		start = SOURCE.index("async function openTask(")
		body = SOURCE[start:SOURCE.index('api("/api/term", { json: payload', start)]
		self.assertIn("await terminalLibraryReady();", body)

	def test_a_new_version_is_fetched_past_the_cache(self):
		page = (ROOT / "admin/templates/index.html").read_text()
		for name in ("xterm.js", "xterm-addon-fit.js", "xterm.css"):
			self.assertIn(f"/static/vendor/{name}?v={{{{ asset_version }}}}", page)


if __name__ == "__main__":
	unittest.main()
