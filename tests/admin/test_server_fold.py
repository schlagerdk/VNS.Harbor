"""Each server's sites on the overview fold away under its name, the choice kept in the browser; a search shows what it
finds on a folded server too (1.0.206)"""
import json
from pathlib import Path
import subprocess
import unittest

ADMIN = Path(__file__).resolve().parents[2] / "admin"


def function_source(text, name):
	"""A top-level JS function's source, up to the closing brace at the start of a line"""
	start = text.index(f"\nfunction {name}(") + 1
	return text[start:text.index("\n}\n", start) + 2]


HARNESS = """
class Node {
	constructor(tag, props = {}) { Object.assign(this, props); this.tag = tag; this.children = []; this.attrs = {}; this.classes = new Set(); }
	setAttribute(name, value) { this.attrs[name] = value; }
	prepend(child) { this.children.unshift(child); }
	get classList() { const classes = this.classes; return { add: (name) => classes.add(name), toggle: (name, on) => on ? classes.add(name) : classes.delete(name), contains: (name) => classes.has(name) }; }
}
const el = (tag, props) => new Node(tag, props);
const svgIcon = () => null;
const stored = {};
const localStorage = { getItem: (key) => stored[key] ?? null, setItem: (key, value) => { stored[key] = value; } };
let query = "";
let foldedServers = new Set();
%s
const make = (key) => { const head = new Node("div"); const section = new Node("section"); serverFold(key, section, head); return { head, section, toggle: head.children[0] }; };
const out = {};
let one = make("prod-01");
out.openAtFirst = !one.section.classes.has("folded");
one.toggle.onclick({ stopPropagation() {} });
out.foldedByChevron = one.section.classes.has("folded") && one.toggle.attrs["aria-expanded"] === "false";
out.stored = JSON.parse(stored["vns-site-servers-folded"]);
// Drawn again, it stays folded; a click on the head (not on a button in it) opens it
one = make("prod-01");
out.keptFolded = one.section.classes.has("folded");
one.head.onclick({ target: { closest: () => null } });
out.openedByHead = !one.section.classes.has("folded");
one.head.onclick({ target: { closest: () => ({}) } });
out.buttonInHeadIgnored = !one.section.classes.has("folded");
// The empty room beside its name is the head itself: nothing happens there (1.0.233)
one.head.onclick({ target: one.head });
out.emptyRoomIgnored = !one.section.classes.has("folded");
// A search shows a folded server's sites, without the chevron
one.toggle.onclick({ stopPropagation() {} });
query = "shop";
one = make("prod-01");
out.searchShows = !one.section.classes.has("folded") && one.toggle.hidden === true;
console.log(JSON.stringify(out));
"""


class ServerFoldTests(unittest.TestCase):
	def test_a_server_folds_and_stays_folded(self):
		source = function_source((ADMIN / "static/app.js").read_text(), "serverFold")
		result = subprocess.run(["node", "-e", HARNESS % source], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		out = json.loads(result.stdout)
		self.assertEqual(out.pop("stored"), ["prod-01"])
		self.assertEqual(out, {key: True for key in out}, out)


	def test_the_head_keeps_its_height_when_folded(self):
		"""Its grid-or-list choice taken out when folded made the head lower: it jumped up and down (1.0.234)"""
		import re
		css = (ADMIN / "static/style.css").read_text()
		folded = [line for line in css.splitlines() if ".site-server-group.folded" in line and ".site-server-layout" in line and "visibility" in line]
		self.assertTrue(folded, "no rule for the choice when folded")
		self.assertTrue(all("visibility: hidden" in line and not re.search(r"display:\s*none", line) for line in folded), folded)


	def test_a_folded_head_shows_only_what_folds_it(self):
		"""Folded, the empty room beside a head lit it on hover, and a Windows server kept its share and Read again; its
		share stood on its head where no other server has its address (1.0.235)"""
		css = (ADMIN / "static/style.css").read_text()
		self.assertNotIn(".site-server-group.folded .site-server-head:hover", css)
		self.assertIn(".site-server-group.folded .site-server-head:has(> :not(.site-server-layout, .winlist-reread):hover:not(:where(:disabled, .disabled, .off))) { opacity: 1; }", css)
		self.assertIn(".site-server-group.folded :is(.site-server-layout, .winlist-reread) { visibility: hidden; }", css)
		self.assertNotIn("winlist-share", (ADMIN / "static/app.js").read_text())

	def test_a_windows_server_has_grid_or_list_as_the_others(self):
		"""A Windows server's sites were cards only: no grid-or-list choice on its head (1.0.236)"""
		js = (ADMIN / "static/app.js").read_text()
		groups = function_source(js, "windowsSiteGroups")
		self.assertIn("serverLayoutToggle(key)", groups)
		self.assertIn('"cards" + (list ? " list" : "")', groups)
		self.assertIn("windowsSiteCard(server, site, list)", groups)
		card = function_source(js, "windowsSiteCard")
		self.assertIn('className: "site-link-group compact"', card)


	def test_a_windows_sites_card_is_not_clicked(self):
		"""A click anywhere on a Windows site's card opened its files, and the card lit up for it: Files is its button
		(1.0.237)"""
		card = function_source((ADMIN / "static/app.js").read_text(), "windowsSiteCard")
		self.assertIn('el("article", { className: "site winlist-site" },', card)
		self.assertNotIn("onclick: files", card)
		css = (ADMIN / "static/style.css").read_text()
		self.assertIn(".winlist-site { cursor: default; }", css)
		self.assertTrue(all(".winlist-site" in line for line in css.splitlines() if line.startswith(".site:hover")))


if __name__ == "__main__":
	unittest.main()
