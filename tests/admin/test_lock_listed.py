"""A locked site is said Locked wherever sites are listed, not only on its card: Convert, Export, Usage, Users, Tools,
Needs attention, the members' sites, Remove server and Adopt. There it is a badge that only says it; it is undone only by
a button, Locked with Unlock under the pointer: by the site's title, on an environment's card and in Convert (1.0.194)"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"
STYLE = APP_JS.parent / "style.css"


def body(text, start):
	"""A function of app.js, from its start to the line that closes it"""
	at = text.index(start)
	return text[at:text.index("\n}\n", at) + 3]


class LockListedTests(unittest.TestCase):
	def test_the_lock_is_a_badge_found_by_name_and_server(self):
		text = APP_JS.read_text()
		harness = """
const el = (tag, props, ...children) => ({ tag, ...props, children, dataset: {} });
const svgIcon = (name) => "icon:" + name;
const formatDate = () => "01.12.2026";
const envKeyOf = (env) => env.key;
let currentUser = { admin: true };
%s
%s
let allSites = [
	{ name: "a.example.com", locked: { by: "admin" }, env_locks: { test: { by: "admin" } }, environments: [] },
	{ name: "a.example.com", harbor_server: "member", locked: null, env_locks: { test: { by: "admin" } }, environments: [] },
	{ name: "b.example.com", locked: null, env_locks: {}, environments: [] },
];
const marks = (site, env) => listedLockMarks(site, env).map((badge) => [badge.tag, badge.className, badge.children[1]]);
const found = {
	here: marks(listedSite("a.example.com")),
	// The whole site's lock is the one said, not its environment's as well
	hereTest: listedLockMarks(listedSite("a.example.com"), { key: "test" }).length,
	member: marks(listedSite("a.example.com", "member")),
	memberTest: marks(listedSite("a.example.com", "member"), { key: "test" }),
	memberProd: marks(listedSite("a.example.com", "member"), { key: "prod" }),
	open: marks(listedSite("b.example.com")),
	gone: marks(listedSite("c.example.com")),
	unknownServer: listedSite("b.example.com", "other"),
	button: lockToggle(listedSite("a.example.com")),
	action: lockToggle(listedSite("a.example.com"), null, null, { action: true }).className,
};
currentUser = { admin: false };
found.user = lockToggle(listedSite("a.example.com"));
console.log(JSON.stringify(found));
""" % (body(text, "function lockedText("), text[text.index("// Locked, a badge wherever a lock is shown"):text.index("function compactEnvironmentRow(")])
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		found = json.loads(result.stdout)
		# Only said: a badge, never a button that unlocks it
		self.assertEqual(found["here"], [["span", "lock-info", "Locked"]])
		self.assertEqual(found["hereTest"], 1)
		# The same name on a member is that member's site, with its own lock
		self.assertEqual(found["member"], [])
		self.assertEqual(found["memberTest"], [["span", "lock-info", "Locked"]])
		self.assertEqual(found["memberProd"], [])
		self.assertEqual(found["open"], [])
		self.assertEqual(found["gone"], [])
		self.assertIsNone(found["unknownServer"])
		button = found["button"]
		self.assertEqual((button["tag"], button["type"], button["dataset"]["tone"]), ("button", "button", "amber"))
		self.assertIn("by admin", button["title"])
		self.assertEqual([part["children"][1] for part in button["children"]], ["Locked", "Unlock"])
		self.assertIn("lock-toggle", button["className"])
		# In Convert…'s place: as large as it, not small
		self.assertEqual(found["action"], "toned-action lock-toggle as-action")
		# A lock is the administrators'
		self.assertIsNone(found["user"])

	def test_every_list_of_sites_says_it(self):
		text = APP_JS.read_text()
		lists = ("function siteCard(", "function drawSiteAttention(", "function siteGrantRow(",
			"function toolUsage(", "function askRemoveServer(", "function renderMemberSites(", "function openAdoptDialog(")
		for start in lists:
			with self.subTest(start):
				self.assertIn("listedLockMarks(", body(text, start))

	def test_only_a_button_unlocks_it(self):
		"""A badge never unlocks (1.0.194): only Locked by the site's title, on an environment's card and in Convert"""
		text = APP_JS.read_text()
		callers = [text[:at].count("\n") + 1 for at in (match.start() for match in re.finditer(r"lockToggle\(", text))]
		places = sorted({re.findall(r"\n(?:async )?function (\w+)\(", text[:text.index("\n", sum(len(line) + 1 for line in text.split("\n")[:line - 1]))])[-1] for line in callers})
		self.assertEqual(places, ["envPanel", "listedSiteLock", "lockToggle", "siteLockControl"])
		self.assertIn("const toggle = lockToggle(site, env);", body(text, "function envPanel("))
		# Clicked, it opens no card it stands in
		toggle = body(text, "function lockToggle(")
		self.assertIn("event.preventDefault();", toggle)
		self.assertIn("event.stopPropagation();", toggle)

	def test_locked_says_unlock_under_the_pointer(self):
		css = STYLE.read_text()
		# Both words in one place, the hidden one only hidden: it does not jump under the pointer
		self.assertIn("button.lock-toggle > span { display: inline-flex; grid-area: 1 / 1;", css)
		self.assertIn("button.lock-toggle .lock-open { visibility: hidden; }", css)
		# The padlock stays put: both words start where their column does, not each centred on its own
		self.assertIn("button.lock-toggle { display: inline-grid; grid-template-columns: max-content; justify-content: center; justify-items: start;", css)
		self.assertNotRegex(css, r"button\.lock-toggle[^{]*\.lock-(open|shut)[^{]*\{ display: none")
		self.assertIn("button.lock-toggle:hover:not(:where(:disabled, .disabled, .off)), button.lock-toggle:focus-visible { --tone: var(--green); }", css)
		self.assertNotIn("site-locked-mark", css + APP_JS.read_text())
		# A button looks as Harbor's other toned buttons, never as a badge (a badge only says it, a button does it)
		self.assertNotRegex(css, r"button\.lock-toggle[^{]*\{[^}]*border-radius")

	def test_settings_lists_lock_and_unlock_alike(self):
		"""Some only said Locked, some could only unlock, and the lines lit up with nothing to click (2026-12-16)"""
		text = APP_JS.read_text()
		for start in ("openConvertSettings", "openExportSettings", "openChangesSettings", "openUmbracoSettings"):
			with self.subTest(start):
				panel = body(text, f"async function {start}(")
				self.assertIn("...listedSiteLock(", panel)
				self.assertIn("...listedEnvLock(", panel)
				self.assertNotRegex(panel, r"listedLockMarks\(|lockBadge\(|envLockedMark\(")
		self.assertNotRegex(STYLE.read_text(), r"\.(convert-entry|usage-meter)[^ {]*:hover")
		harness = """
const el = (tag, props, ...children) => ({ tag, ...props, children, dataset: {} });
const svgIcon = (name) => name, tonedButton = (text) => ({ text, classList: { add() {} } }), lockToggle = () => ({ text: "Locked" }), lockedText = () => "";
const envKeyOf = (env) => env.key, isTarget = (env) => env.key !== "main";
let currentUser = { admin: true };
%s
const main = { key: "main" }, test = { key: "test" };
const open = { env_locks: {} }, locked = { locked: {}, env_locks: { test: {} } }, alone = { env_locks: { test: {} } };
const both = { env_locks: {}, environments: [main, test] }, mainAlone = { env_locks: { main: {} }, environments: [main, test] };
const site = (which) => listedSiteLock(which).map((button) => button.text), env = (which, one) => listedEnvLock(which, one).map((button) => button.children[0]);
const found = [site(open), site(locked), site({ admin: true }), site(null), env(open, main), env(open, test), env(alone, test), env(locked, test), env(open, null), env(both, main), env(mainAlone, main), env(mainAlone, test)];
currentUser = { admin: false };
console.log(JSON.stringify([...found, site(open), env(alone, test)]));
""" % (body(text, "function listedSiteLock(") + body(text, "function listedEnvLock("))
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [["Lock site"], ["Locked"], [], [], [], ["unlock"], ["lock"], [], [],
			# The main site alone, its environments open: where it has any
			["unlock"], ["lock"], ["unlock"], [], []])

	def test_changes_is_only_seen_on_a_locked_site(self):
		changes = body(APP_JS.read_text(), "async function openChangesSettings(")
		self.assertIn("...(held ? [...heldCount(", changes)
		self.assertIn("end.prepend(...heldCount(changedThere));", changes)
		self.assertIn("...(heldAny(listed) ? [changesState(total, onOff(siteOn, `Changes of ${item.site}`, null))]", changes)

	def test_a_locked_site_is_exported_without_being_deleted(self):
		"""A customer moving away is given theirs while it is locked: Export… stays, its deletion waits until it is unlocked"""
		text = APP_JS.read_text()
		export = body(text, "async function openExportSettings(")
		self.assertIn('[tonedButton("Export…", "download", "purple", () => askExport(site, locked, server))]', export)
		dialog = body(text, "function askExport(")
		self.assertIn("...(locked ? [el(\"p\"", dialog)
		self.assertIn(": [remove, warning, databases]), ...notes]", dialog)

	def test_convert_says_it_once_in_convert_s_place(self):
		"""Harbor changes nothing of it until it is unlocked: no Convert… or Roll back…. An environment locked alone has
		a shut padlock by its badge; a whole site locked has it once, by its name, not on each row. Clicked, it unlocks it on its own server and the list is
		drawn again"""
		text = APP_JS.read_text()
		convert = body(text, "async function openConvertSettings(")
		self.assertIn("const locked = siteLocked || Boolean(envHere && currentUser?.admin && siteHere?.env_locks?.[envKeyOf(envHere)]);", convert)
		self.assertIn("...(locked ? [] : item.can_rollback ?", convert)
		# Faded as a locked site's card, all but what can still be used
		self.assertIn('className: "convert-entry" + (locked ? " is-locked" : "")', convert)
		self.assertIn('+ (listedSite(site, server)?.locked ? " is-locked" : "") },', convert)
		# Faded, not lighter under the pointer
		self.assertNotIn(".convert-entry.is-locked:hover", STYLE.read_text())
		toggle = body(text, "function lockToggle(")
		self.assertIn("env ? toggleEnvLock(site, env, true, server) : toggleSiteLock(site, true, server)", toggle)
		self.assertIn("!currentUser?.admin) return null", toggle)
		for start in ("async function toggleSiteLock(", "async function toggleEnvLock("):
			with self.subTest(start):
				self.assertIn("api(viaPath(server, `/api/sites/", body(text, start))

	def test_what_can_be_used_is_never_faded(self):
		"""Locked: only what is merely shown is faded. An address, a name that opens, a limit and the lock itself are not, nor
		is the part they stand in as a whole (its Disk was faded on a locked site's page, though it set the limit): one
		rule for the site's page and every list"""
		style = STYLE.read_text()
		rules = [rule for rule in re.findall(r"([^{}]+)\{ opacity: \.55; filter: saturate\(\.25\); \}", style) if "is-locked" in rule]
		self.assertEqual(len(rules), 1, "one rule (a site's card has its own, with a transition)")
		# Its last day too (1.6.52): set and changed on a locked site
		usable = ":is(button:not(:disabled), a[href], input:not(:disabled), .lock-info, .badge.expiry)"
		self.assertEqual(rules[0].count(f":not({usable}, :has({usable}), dt:has(+ dd {usable}))"), 2)
		for part in (".env", ".detail-title", "#site-layout", "#site-targets", ".convert-group-head", ".convert-row"):
			with self.subTest(part):
				self.assertEqual(len(re.findall(re.escape(part) + r"(?![\w-])", rules[0])), 2)

	def test_what_goes_in_an_export_looks_alike(self):
		"""Each environment has the same icon and the same line, what it is and its server, in that server's colour"""
		dialog = body(APP_JS.read_text(), "function askExport(")
		self.assertIn('const where = env.where || server || currentUser.server_me || "";', dialog)
		self.assertIn('[env.label, where].filter(Boolean).join(" · "), true, "globe");', dialog)
		self.assertIn('setProperty("--option-tone", serverTone(where))', dialog)

	def test_a_locked_site_s_packages_are_only_shown(self):
		"""Their names are not copied, and their rows do not light up, on a locked site"""
		text = APP_JS.read_text()
		self.assertNotIn("package-copy", re.search(r'const LOCKED_KEEPS = "([^"]+)"', text).group(1))
		self.assertIn('const nameButton = site.locked ? shown : el("button", {', text)
		self.assertIn("...(site.locked ? {} : { title: `Copy ${item.name}`", text)
		self.assertIn(".package-row:not(.only-shown):hover", STYLE.read_text())

	def test_the_packages_do_not_hold_the_page_s_scroll(self):
		"""The page scrolls on from the list's end, on a locked site too"""
		rules = re.findall(r"^\.site-layout\.with-packages[^{\n]*\.package-list \{([^}]*)\}", STYLE.read_text(), re.M)
		self.assertEqual(len(rules), 1)
		self.assertIn("overflow-y: auto", rules[0])
		self.assertNotIn("overscroll-behavior", rules[0])

	@unittest.skipUnless(shutil.which("node"), "node is needed")
	def test_the_lock_keeps_its_place_until_the_list_is_drawn(self):
		"""Unlocked, the button was taken away before the list was drawn again: Export… stood in its place for a moment, and
		the click meant for it hit Lock site"""
		text = APP_JS.read_text()
		source = "\n".join(text[text.index(start):text.index("\n}\n", text.index(start)) + 3]
			for start in ("function lockToggle(", "async function redrawnAfterLock(", "function listedSiteLock(", "function listedEnvLock("))
		script = """
const currentUser = { admin: true }, svgIcon = () => null, lockedText = () => "", envKeyOf = (env) => env.key, isTarget = () => true;
const el = (tag, props) => ({ dataset: {}, classList: { add() {} }, disabled: false, removed: false, remove() { this.removed = true; }, ...props });
const tonedButton = (text, icon, tone, onclick) => el("button", { onclick });
const toggleSiteLock = async () => true, toggleEnvLock = async () => true;
let done; const run = (action) => { done = action(); };
""" + source + """
(async () => {
	const seen = [];
	for (const make of [(after) => listedSiteLock({ locked: {} }, after), (after) => listedSiteLock({}, after), (after) => listedEnvLock({}, { key: "test" }, after)]) {
		let during; const [button] = make(async () => { during = [button.removed, button.disabled]; });
		button.onclick({ preventDefault() {}, stopPropagation() {} });
		await done;
		seen.push([...during, button.disabled]);
	}
	console.log(JSON.stringify(seen));
})();
"""
		ran = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(ran.returncode, 0, ran.stderr)
		self.assertEqual(json.loads(ran.stdout), [[False, True, False]] * 3)

	def test_nothing_disabled_looks_different_under_the_pointer(self):
		"""A disabled button had its own look again under the pointer, heavier than its part's: On | Off of a locked site's
		Changes lit up"""
		self.assertNotIn(":disabled:hover", STYLE.read_text())

	def test_usage_only_says_it(self):
		"""A lock stops nothing on Usage (its limits are Harbor's own, set all the same), so there it is a badge: no button,
		no padlock and nothing faded"""
		usage = body(APP_JS.read_text(), "async function openUsageSettings(")
		self.assertIn("lockBadge(siteOf(item.name))", usage)
		self.assertIn("envLockedMark(siteOf(item.site), env)", usage)
		self.assertNotRegex(usage, r"listedSiteLock\(|listedEnvLock\(|is-locked")

	def test_a_lock_is_said_once(self):
		"""A locked site's environments say nothing of their own locks on its card and page: the site's says it"""
		text = APP_JS.read_text()
		self.assertEqual(len(re.findall(r"site\.locked \? null : envLockedMark\(site, env\)", text)), 2)
		self.assertIn("if (envLocked && !site.locked) heading.append(envLockedMark(site, env));", text)
		# By the site's title: Lock site, the whole site (an environment has its own Lock); Check below it is not amber
		self.assertIn('tonedButton("Lock site", "lock", "amber", () => toggleSiteLock(site, false))', body(text, "function siteLockControl("))
		# Not on the admin site, Harbor itself
		self.assertIn("if (!currentUser.admin || (site.admin && !locked)) return null;", body(text, "function siteLockControl("))
		self.assertIn('"Check": ["download", "teal"]', text)
		# Lock among an environment's actions, never the main site's (Lock site by the title locks that); a main site
		# locked alone before can still be unlocked there
		self.assertIn("!site.locked && (envLocked || isTarget(env))) {", body(text, "function envPanel("))
		# At the right, before Delete site or Remove environment, set off from it by a thin line
		panel = body(text, "function envPanel(")
		self.assertIn('const end = manage.querySelector(":scope > .push-right, :scope > button.danger");', panel)
		self.assertIn('end.classList.add("group-start");', panel)
		self.assertIn('envLock.classList.add("push-right");', panel)
		self.assertIn(".actions > .push-right + button.group-start { margin-left: 17px; }", STYLE.read_text())
		# On the page an environment's Locked badge only says it; the button among its actions unlocks it
		# Lock site, as Delete site beside it, in amber with a padlock
		self.assertIn('addManage("Lock site", () => toggleEnvLock(site, env, false), "env-lock");', text)
		self.assertIn('"Lock site": ["lock", "amber"]', text)


if __name__ == "__main__":
	unittest.main()
