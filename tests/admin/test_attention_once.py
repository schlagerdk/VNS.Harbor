"""An environment on a member, managed from here, is looked at by two keep-alives: its own server's (by its name there)
and this one's (site/target, by its address). Needs attention said it twice, with two messages (1.6.53)"""
from pathlib import Path
import json
import shutil
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


def part(text, start, end):
	at = text.index(start)
	return text[at:text.index(end, at)]


def problems(dismissed=None):
	source = APP_JS.read_text()
	code = part(source, "const KEEP_ALIVE_WORDS = ", "// Whether something is wrong with it, or soon is:")
	harness = r"""
const isTarget = (env) => Boolean(env.target), envKeyOf = (env) => env.target || "main";
const isRemoteEnv = (env) => Boolean(env.host), isMissingEnv = () => false;
const managedElsewhere = new Set(["prod-01|mit.example.com"]);
let currentUser = { admin: false, usage_over: [] };
const USAGE_NEAR = 0.9, EXPIRY_SOON = 14, siteDiskTotal = () => 0;
let attentionDismissed = __DISMISSED__;
__CODE__
keepAliveProblems = [
	{ server: "prod-01", name: "mit.example.com", check: "down", message: "timed out", since: 100 },
	{ server: "", name: "test.mit.example.com/production-2", check: "down", message: "The read operation timed out", since: 400 },
	{ server: "", name: "test.mit.example.com", check: "down", message: "timed out", since: 400 },
];
const site = { name: "test.mit.example.com", harbor_server: "", environments: [
	{ binding: "test.mit.example.com", state: "active" },
	{ target: "production-2", host: "prod-01", binding: "mit.example.com", state: "active" }] };
console.log(JSON.stringify(siteProblems(site).map((item) => ({ env: envKeyOf(item.env), why: item.why, since: item.since, key: item.key, also: item.also || [] }))));
"""
	script = harness.replace("__DISMISSED__", json.dumps(dismissed or {})).replace("__CODE__", code)
	found = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
	return sorted(found, key=lambda item: item["env"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class AttentionOnceTests(unittest.TestCase):
	def test_one_environment_found_by_two_keep_alives_is_said_once(self):
		found = problems()
		self.assertEqual([item["env"] for item in found], ["main", "production-2"])
		production = found[1]
		# By the latest of them, the other's kept to be cleared with it
		self.assertEqual(production["why"], "Not answering: The read operation timed out")
		self.assertEqual(production["since"], 400)
		self.assertEqual(production["key"], "site:|test.mit.example.com/production-2|down")
		self.assertEqual(production["also"], [{"key": "site:prod-01|mit.example.com|down", "seen": "100"}])

	def test_cleared_for_both_it_is_gone_and_comes_again_when_one_finds_it_again(self):
		both = {"site:prod-01|mit.example.com|down": "100", "site:|test.mit.example.com/production-2|down": "400"}
		self.assertEqual([item["env"] for item in problems(both)], ["main"])
		# Only one cleared: the other still says it
		one = {"site:|test.mit.example.com/production-2|down": "400"}
		self.assertEqual([item["env"] for item in problems(one)], ["main", "production-2"])


if __name__ == "__main__":
	unittest.main()
