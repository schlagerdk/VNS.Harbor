"""Multi action on a master's list of every server's sites: each site is worked on where it is. All were sent to the
master, which said "Unknown site" for a member's (1.0.148)"""
import json
from pathlib import Path
import subprocess
import unittest

ADMIN = Path(__file__).resolve().parents[2] / "admin"


def function_source(text, name):
	"""A top-level JS function's source, up to the closing brace at the start of a line"""
	start = text.index(f"\nfunction {name}(") + 1
	return text[start:text.index("\n}\n", start) + 2]


class MultiActionTests(unittest.TestCase):
	def test_each_server_gets_a_task_with_its_own_sites(self):
		text = (ADMIN / "static/app.js").read_text()
		start = text.index("multiForm.onsubmit = ")
		submit = text[start:text.index("\n};\n", start) + 4]
		harness = """
const calls = [];
const allSites = [{ name: "dev.example.com", harbor_server: "test-01" }, { name: "own.example.com" },
	{ name: "test.example.com", harbor_server: "test-01" }, { name: "shop.example.com", harbor_server: "prod-01" }];
const multiSites = new Set(["dev.example.com", "own.example.com", "test.example.com", "shop.example.com"]);
const multiForm = {}, multiDialog = { close() {} };
let multiSelecting = true;
const $ = () => ({});
const formValues = () => ({ action: "check" });
const openTask = async (payload, options) => { calls.push([options?.server ?? null, payload.kind, payload.action, payload.sites]); };
const renderSites = () => {}, syncMultiAction = () => {};
let done;
const finished = new Promise((resolve) => { done = resolve; });
const run = (action) => action().then(done);
%s
%s
multiForm.onsubmit({ preventDefault() {} });
finished.then(() => console.log(JSON.stringify(calls)));
""" % (function_source(text, "multiSitesByServer"), submit.replace("let submittingMulti", "var submittingMulti"))
		result = subprocess.run(["node", "-e", "let submittingMulti = false;\n" + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [
			["test-01", "bulk", "check", ["dev.example.com", "test.example.com"]],
			["", "bulk", "check", ["own.example.com"]],
			["prod-01", "bulk", "check", ["shop.example.com"]],
		])


if __name__ == "__main__":
	unittest.main()
