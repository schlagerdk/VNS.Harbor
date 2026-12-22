"""Needs attention apart by kind: what is wrong, what soon is, and what is only told, each a box of its own in its colour,
the worst first, a Windows site's last day among the others by its colour (1.6.50, one box each 1.6.51)"""
from pathlib import Path
import json
import shutil
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


def part(text, start, end):
	at = text.index(start)
	return text[at:text.index(end, at)]


def drawn(rows, windows=()):
	code = part(APP_JS.read_text(), "function attentionChange(row) {", "function siteCard(site) {")
	harness = r"""
const el = (tag, props = {}, ...children) => ({ tag, ...props, children: children.flat() });
const box = { hidden: false, classes: new Set(), classList: { toggle(name, on) { on ? box.classes.add(name) : box.classes.delete(name); } },
	replaceChildren(...children) { box.children = children; }, querySelectorAll: () => [] };
const $ = () => box;
const svgIcon = (name) => ({ icon: name });
const tonedButton = (text) => ({ button: text });
const ROWS = __ROWS__, WINDOWS = __WINDOWS__;
const siteProblems = (site) => site.problems;
const attentionDismissed = {};
const EXPIRY_SOON = 14;
const expiryTone = (expiry) => expiry.days <= 1 ? "bad" : expiry.days <= 4 ? "warn" : "info";
const expirySeen = (expiry) => String(expiry.days);
const expiryText = (expiry) => `Expires in ${expiry.days} days`;
const environmentLabel = () => "Live", envKeyOf = () => "live", bindingLabel = (env) => env.binding, siteTitle = (site) => site.name;
const listedLockMarks = () => [], currentUser = { admin: true }, formatDate = String;
__CODE__
drawSiteAttention([{ name: "site", problems: ROWS.map((row) => ({ env: { binding: row.name }, ...row })) }], [{ name: "win", sites: WINDOWS }]);
const text = (node) => node.textContent || "";
console.log(JSON.stringify(box.children.map((part) => [part.className, part.children[0].children[1].textContent + " " + part.children[0].children[2].textContent,
	...part.children.slice(1).map((node) => node.className.replace("site-attention-row ", "").replace("opens ", "") + " " + text(node.children[1]))])));
"""
	script = harness.replace("__ROWS__", json.dumps(list(rows))).replace("__WINDOWS__", json.dumps(list(windows))).replace("__CODE__", code)
	return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class AttentionGroupTests(unittest.TestCase):
	def test_each_kind_a_box_of_its_own_the_worst_first(self):
		result = drawn([{"name": "a.example.com", "tone": "info", "why": "soon"}, {"name": "b.example.com", "tone": "bad", "why": "down"},
			{"name": "c.example.com", "tone": "warn", "why": "near"}],
			[{"folder": "d", "binding": "d.example.com", "expiry": {"days": 9}}])
		self.assertEqual(result, [
			["site-attention bad", "Needs attention 1", "bad b.example.com"],
			["site-attention warn", "Warnings 1", "warn c.example.com"],
			["site-attention info", "Coming up 2", "info a.example.com", "info d.example.com"]])

	def test_expiry_on_a_locked_site_too_and_clear_at_the_end(self):
		"""Expiry… was left out of a locked site's row, and Clear moved into its place: Expiry… is there on a locked site
		too, whose date waits until it is unlocked, and Clear last at the row's end (1.6.52)"""
		code = part(APP_JS.read_text(), "function attentionChange(row) {", "// Each problem of the sites given")
		harness = r"""
const tonedButton = (text) => ({ button: text });
const run = () => {}, toggleSiteLock = () => {}, toggleEnvLock = () => {}, askExpiry = () => {}, changeUsageLimit = () => {}, askEnvironmentLimit = () => {};
const envKeyOf = (env) => env.key, currentUser = { admin: true };
""" + code + r"""
const said = (row) => attentionChange({ env: { key: "prod" }, ...row })?.button || null;
console.log(JSON.stringify([
	said({ check: "expiry", site: {} }),
	said({ check: "expiry", site: { locked: { by: "x" } } }),
	said({ check: "expiry", site: { env_locks: { prod: {} } } }),
	said({ check: "expiry", site: { managed_by: "master" } }),
	said({ check: "down", site: {} }),
]));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)
		self.assertEqual(json.loads(result.stdout), ["Expiry…", "Expiry…", "Expiry…", None, None])
		text = APP_JS.read_text()
		# Close together at the row's end: what changes it, Open, Clear last
		# The row opens it: no Open button, what changes it before Clear
		self.assertNotIn('tonedButton("Open", "chevron", "blue", open)', text)
		self.assertIn('className: "site-attention-row opens "', text)

	def test_one_kind_alone_is_one_box(self):
		self.assertEqual(drawn([], [{"folder": "d", "binding": "d.example.com", "expiry": {"days": 9}}]), [["site-attention info", "Coming up 1", "info d.example.com"]])


if __name__ == "__main__":
	unittest.main()
