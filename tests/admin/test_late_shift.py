"""Needs attention is read after the page is drawn: coming in late, it moved the buttons below it as they were aimed at,
and the click hit another. It waits while the pointer moves, keeps the page still when it lands above what is in view,
and a click just after it came is not taken (1.6.33)"""
from pathlib import Path
import json
import shutil
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


def part(text, start, end):
	at = text.index(start)
	return text[at:text.index(end, at)]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class LateShiftTests(unittest.TestCase):
	def test_what_comes_late_never_moves_what_is_aimed_at(self):
		text = APP_JS.read_text()
		code = part(text, "const LATE_QUIET =", "// What waits on the part open, above its cards")
		harness = r"""
const assert = require("node:assert/strict");
let now = 10000;
const performance = { now: () => now };
const listeners = {};
const addEventListener = (kind, handler) => { listeners[kind] = handler; };
const timers = [];
const setTimeout = (run, wait) => { timers.push({ run, at: now + wait }); return timers.length; };
const clearTimeout = (id) => { if (id) timers[id - 1].run = null; };
const tick = (ms) => { now += ms; for (const timer of timers.filter((item) => item.run && item.at <= now)) { const run = timer.run; timer.run = null; run(); } };
let scrolled = 0;
const window = { scrollBy: (x, y) => { scrolled += y; } };
const cards = (top) => ({ isConnected: true, top, getBoundingClientRect() { return { top: this.top }; } });
const click = () => { let stopped = false; listeners.click({ isTrusted: true, preventDefault() { stopped = true; }, stopPropagation() {} }); return stopped; };
""" + code + r"""
// The pointer moving over the page: it waits, and comes once the pointer has been still
let under = cards(300), drawn = 0;
listeners.pointermove();
withoutShift("a", () => under, () => { drawn += 1; under.top += 60; });
assert.equal(drawn, 0);
tick(400);
listeners.pointermove();
tick(500);
assert.equal(drawn, 0, "still moving");
tick(900);
assert.equal(drawn, 1);
// Just after it came, a click on the page is not taken; a moment later it is
assert.equal(click(), true);
tick(700);
assert.equal(click(), false);
// Caused by a click or a key (a filter chosen): drawn at once
listeners.pointermove();
listeners.pointerdown();
withoutShift("a", () => under, () => { drawn += 1; under.top += 60; });
assert.equal(drawn, 2);
assert.equal(click(), false, "what the user changed takes the next click");
// Landing above what is in view: the page is scrolled by as much, and nothing seen moves, so clicks go on
tick(2000);
listeners.pointermove();
under = cards(-200);
withoutShift("b", () => under, () => { drawn += 1; under.top += 80; });
assert.equal(drawn, 3);
assert.equal(scrolled, 80);
assert.equal(click(), false);
// A pointer that never stops: it comes after LATE_WAIT_MOST
tick(2000);
under = cards(300);
const keepMoving = () => { listeners.pointermove(); withoutShift("c", () => under, () => { drawn += 1; }); };
for (let waited = 0; waited < LATE_WAIT_MOST + 400 && drawn === 3; waited += 200) { keepMoving(); tick(200); }
assert.equal(drawn, 4);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_the_sites_read_again_leave_the_page_where_it_is_scrolled_to(self):
		"""Web Server went to its top each time its sites were read again (every 15 seconds): Needs attention measured the
		page while the cards were taken out, and the browser cannot stay scrolled down a page that short (1.6.46)"""
		text = APP_JS.read_text()
		code = part(text, "function renderSites() {", "// A Windows server's sites, listed where they are")
		harness = r"""
const assert = require("node:assert/strict");
const nodes = {};
const $ = (id) => nodes[id] ||= { children: [], classes: new Set(), dataset: {}, focus() {}, get childElementCount() { return this.children.length; },
	replaceChildren(...items) { this.children = items; }, append(...items) { this.children.push(...items); },
	classList: { toggle: () => {}, add: () => {}, remove: () => {} } };
const document = { activeElement: {}, body: {}, querySelector: () => null };
const currentUser = { admin: true, create_sites: true }, serverContext = "", memberSites = [], multiSites = new Set(), phoneWidth = { matches: false };
let query = "", filter = "all", currentView = "sites", siteLayout = "grid", sitesListed = 0, windowsListed = 0;
const sites = ["a", "b", "c"].map((name) => ({ name, environments: [] }));
const listedSites = () => sites, overviewSites = listedSites, matches = () => true, sitesStillRead = () => false, namesServers = () => false;
const renderStats = () => {}, renderMultiSelection = () => {}, showNewSiteButton = () => {}, updateSiteActivity = () => {}, renderCardUpdateChecks = () => {};
const decorate = () => {}, renderMemberSites = () => {}, windowsSiteGroups = () => [], siteCard = (site) => site.name;
let layoutApplied = 0;
const applySiteLayout = () => { layoutApplied += 1; };
const measured = [];
const renderSiteAttention = () => { measured.push([$("#sites").children.length, layoutApplied]); };
""" + code + r"""
renderSites();
renderSites();
// Measured with the cards as they stood, before anything of them is changed; all are there again after
assert.deepEqual(measured, [[0, 0], [3, 1]]);
assert.deepEqual($("#sites").children, ["a", "b", "c"]);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_the_parts_needs_attention_goes_through_it(self):
		text = APP_JS.read_text()
		self.assertIn('withoutShift("attention-strip", under, drawAttentionStripNow);', text)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class AttentionButtonTests(unittest.TestCase):
	"""On a reload Needs attention came in parts above the cards, members and Windows servers after the sites, each
	moving the cards as they were clicked: it is a button in the top bar, in the colour of the worst, with its list in
	a menu, and nothing on the page moves when it comes (1.6.52)"""

	def run_button(self, rows):
		text = APP_JS.read_text()
		code = part(text, "function renderSiteAttention() {", "$(\"#btn-attention\").onclick")
		harness = r"""
const assert = require("node:assert/strict");
const node = () => ({ hidden: false, dataset: {}, textContent: "", title: "", classes: new Set(), attrs: {},
	classList: { toggle(name, on) { on ? this.owner.classes.add(name) : this.owner.classes.delete(name); } },
	setAttribute(key, value) { this.attrs[key] = value; }, querySelector: () => null, replaceChildren(...items) { this.children = items; } });
const el = (tag, props = {}) => ({ tag, ...props });
const nodes = {};
const $ = (id) => { if (!nodes[id]) { nodes[id] = node(); nodes[id].classList.owner = nodes[id]; } return nodes[id]; };
$("#attention-menu").hidden = true;
const ROWS = __ROWS__;
const overviewSites = () => [], windowsSites = [], currentUser = { admin: true };
const attentionRows = () => ROWS;
let drawn = 0;
const drawSiteAttention = () => { drawn += 1; };
const svgIcon = (name) => ({ name });
const ATTENTION_GROUPS = [{ tone: "bad", label: "Needs attention", icon: "alert" }, { tone: "warn", label: "Warnings", icon: "alert" }, { tone: "info", label: "Coming up", icon: "clock" }];
""" + code + r"""
renderSiteAttention();
const button = $("#btn-attention");
console.log(JSON.stringify({ hidden: button.hidden, tones: [...button.classes], counts: ($("#attention-count").children || []).map((item) => [item.className, item.textContent]), title: button.title, drawn }));
// Open: drawn, and not again while it says the same
$("#attention-menu").hidden = false;
renderSiteAttention();
renderSiteAttention();
assert.equal(drawn, ROWS.length ? 1 : 0);
"""
		result = subprocess.run(["node", "-e", harness.replace("__ROWS__", json.dumps(rows))], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return json.loads(result.stdout)

	def test_a_count_of_each_kind_in_its_colour(self):
		"""One problem and four coming up showed a red 5, as if all five were problems: a count of each kind in its colour"""
		shown = self.run_button([{"key": "a", "tone": "bad", "why": "down"}, {"key": "b", "tone": "info", "why": "soon"}, {"key": "c", "tone": "info", "why": "soon"}])
		self.assertEqual(shown, {"hidden": False, "tones": ["bad"], "counts": [["count bad", "1"], ["count info", "2"]],
			"title": "Needs attention: 1 · Coming up: 2", "drawn": 0})

	def test_nothing_to_say_no_button(self):
		self.assertTrue(self.run_button([])["hidden"])

	def test_never_on_the_page_above_the_cards(self):
		html = (APP_JS.parents[1] / "templates/index.html").read_text()
		self.assertNotIn('id="site-attention"', html)
		self.assertIn('id="btn-attention"', html)

	def test_what_it_is_read_of_is_asked_beside_the_sites(self):
		"""Keep-alive, what was cleared, the members' keep-alive and the Windows servers' were asked one after another,
		after the sites: it came seconds after the page (1.6.52)"""
		body = part(APP_JS.read_text(), "async function loadSites() {", "// A master's members and their sites")
		sites = body.index('api("/api/sites")')
		for asked in ('api("/api/keep-alive/log")', 'api("/api/attention/dismiss")', 'refreshWindowsSites();', 'viaPath(server, "/api/keep-alive/log")'):
			self.assertLess(body.index(asked), sites, asked)


if __name__ == "__main__":
	unittest.main()
